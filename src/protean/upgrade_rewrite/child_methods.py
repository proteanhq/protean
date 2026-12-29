"""Rewrite calls to the methods that an entity gets for each child list.

The methods are ``add_<field>``, ``remove_<field>``, ``get_one_from_<field>`` and
``filter_<field>``. Each edit replaces only the text between the parts of a call that
stay, so a comment or another rewrite inside an argument survives.
"""

from __future__ import annotations

import ast
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import count, pairwise

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.field_catalog import CatalogField, FieldCatalog, Role
from protean.upgrade_rewrite.field_names import quoted_expression
from protean.upgrade_rewrite.findings import OldForm, old_form
from protean.upgrade_rewrite.imports import ImportChanges, insert_after
from protean.upgrade_rewrite.new_children import NewChildren
from protean.upgrade_rewrite.receivers import Receiver, ReceiverTracer
from protean.upgrade_rewrite.report_rules import project_catalog
from protean.upgrade_rewrite.scope import FUNCTIONS, class_bindings, dotted
from protean.upgrade_rewrite.source import Edit, SourceFile

_PREFIXES = ("add_", "remove_", "get_one_from_", "filter_")
_NOT_FOUND = "No linked entities matching criteria found"
_DROPS_COMMENT = "the rewrite would drop a comment inside this call. Move the comment, then run the command again."
_ONE_ARGUMENT = "the call does not pass one positional argument."
# Types whose collections hold no ``datetime``.
_NO_TIMES = {
    "Any",
    "Boolean",
    "Decimal",
    "Dict",
    "Float",
    "Integer",
    "List",
    "None",
    "Optional",
    "String",
    "Text",
    "UUID",
    "Union",
    "bool",
    "bytes",
    "date",
    "decimal",
    "dict",
    "float",
    "int",
    "list",
    "set",
    "str",
    "typing",
    "uuid",
}
_TIMES = {"DateTime", "datetime"}
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
# The context managers that can stop an exception.
_CATCHING = {"raises", "suppress"}


@dataclass(frozen=True)
class _Site:
    """One call of a child method."""

    call: ast.Call
    func: ast.Attribute
    prefix: str
    name: str
    receiver: Receiver


@dataclass
class _Rewrite:
    """The edits of one call, and what else the report says about it."""

    edits: list[Edit]
    # The offsets of the text that the finding shows.
    start: int
    end: int
    behaviours: list[tuple[str, str]] = field(default_factory=list)


class ChildMethodPass:
    """Rewrite the child method calls that list code can replace, and report the others.

    A call that matches neither a known child list nor a ``reserved`` name gets no edit
    and no finding.
    """

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return the edits, findings and import changes for the calls in ``module``."""
        return _ChildCalls(module, project_catalog(module.project)).run()


class _ChildCalls:
    """Rewrite the child method calls of one module."""

    def __init__(self, module: ModuleContext, catalog: FieldCatalog) -> None:
        self.source: SourceFile = module.source
        self.catalog = catalog
        self.classes = catalog.classes
        self.tracer = ReceiverTracer(module, catalog)
        self.module = self.tracer.module
        self.scope = self.tracer.scope
        self.new_children = NewChildren(self.tracer)
        self.changes = ImportChanges()
        self.edits: list[Edit] = []
        self.forms: list[OldForm] = []

    def run(self) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Rewrite or report each call, in source order."""
        calls = [
            node for node in ast.walk(self.source.tree) if isinstance(node, ast.Call)
        ]
        for call in sorted(calls, key=lambda node: self.source.end(node.func)):
            site = self._site(call)
            if site is not None:
                self._handle(site)
        return self.edits, self.forms, self.changes

    def _site(self, call: ast.Call) -> _Site | None:
        """Return the child method that ``call`` can name, whatever its receiver."""
        func = call.func
        if not isinstance(func, ast.Attribute):
            return None
        prefix = next((p for p in _PREFIXES if func.attr.startswith(p)), None)
        if prefix is None:
            return None
        name = func.attr.removeprefix(prefix)
        return _Site(call, func, prefix, name, self.tracer.trace(func.value))

    def _handle(self, site: _Site) -> None:
        ref = site.receiver.ref
        child = self.tracer.children(ref).get(site.name) if ref is not None else None
        if child is not None and ref is not None:
            self._record(site, self._rewritten(site, ref, child))
        elif ref is not None and self._reserves(ref, site):
            self._record(site, self._reserved(site))
        elif self._may_be_child_list(site):
            self._record(site, self._untraced(site))

    def _may_be_child_list(self, site: _Site) -> bool:
        """Return whether the receiver can be an entity with the child list of ``site``.

        A traced receiver can be one of the classes that extend its class.
        """
        ref = site.receiver.ref
        if ref is not None:
            candidates = self.classes.descendants(ref)
        elif site.name in self.tracer.known_children:
            return True
        else:
            candidates = list(site.receiver.candidates)
        return any(site.name in self.tracer.children(each) for each in candidates)

    def _record(self, site: _Site, outcome: _Rewrite | str) -> None:
        if isinstance(outcome, str):
            self._report(codes.OLD_CHILD_METHOD, site, f"Left unchanged: {outcome}")
            return
        self.edits.extend(outcome.edits)
        written = self.source.apply(outcome.edits, outcome.start, outcome.end)
        self._report(codes.OLD_CHILD_METHOD, site, written.strip(), left=False)
        for code, fix in outcome.behaviours:
            self._report(code, site, fix, left=False, behaviour=True)

    def _report(
        self,
        code: str,
        site: _Site,
        fix: str,
        *,
        left: bool = True,
        behaviour: bool = False,
    ) -> None:
        self.forms.append(
            old_form(
                code,
                self.source.path,
                site.func.end_lineno or site.func.lineno,
                detail=self.source.segment(site.call),
                remediation=fix,
                left=left,
                behaviour=behaviour,
            )
        )

    def _rewritten(
        self, site: _Site, ref: ClassRef, child: CatalogField
    ) -> _Rewrite | str:
        if site.prefix == "add_":
            return self._added(site, child)
        if site.prefix == "remove_":
            return self._removed(site, ref)
        if site.prefix == "filter_":
            return self._filtered(site, child)
        return self._looked_up(site, child)

    # --- text ------------------------------------------------------------

    def _text(self, node: ast.expr) -> str:
        """Return the source of ``node`` on one line."""
        segment = self.source.segment(node)
        return ast.unparse(node) if "\n" in segment else segment

    def _list(self, site: _Site) -> str:
        """Return the source that reads the child list of ``site``."""
        return f"{self._text(site.func.value)}.{site.name}"

    def _method_start(self, site: _Site) -> int:
        return self.source.end(site.func) - len(site.func.attr)

    def _renamed(self, site: _Site, method: str) -> Edit:
        """Return the edit that calls ``method`` of the child list instead."""
        end = self.source.end(site.func)
        return Edit(self._method_start(site), end, f"{site.name}.{method}")

    def _whole(
        self,
        site: _Site,
        edits: list[Edit],
        behaviours: list[tuple[str, str]] | None = None,
    ) -> _Rewrite:
        """Return the rewrite whose finding shows the whole call."""
        start, end = self.source.start(site.call), self.source.end(site.call)
        return _Rewrite(edits, start, end, behaviours or [])

    def _holds_comment(self, site: _Site) -> bool:
        start, end = self._method_start(site), self.source.end(site.call)
        return any(
            token.type == tokenize.COMMENT
            and start <= self.source.token_offset(token.start) < end
            for token in self.source.tokens()
        )

    def _untraced(self, site: _Site) -> str:
        children = self._list(site)
        written = {
            "add_": f"`{children}.append(...)` for each new child",
            "remove_": f"`{children}.remove(...)` for each child",
            "get_one_from_": f"`next((c for c in {children} if ...), None)` and raise when it gives `None`",
            "filter_": f"`[c for c in {children} if ...]`",
        }[site.prefix]
        receiver = self._text(site.func.value)
        ref = site.receiver.ref
        reason = (
            f"the source does not show one class for `{receiver}`"
            if ref is None
            else f"the source shows the class `{ref.name}` for `{receiver}`, and only a class that extends it has the child list `{site.name}`"
        )
        return f"{reason}. When it is an entity with the child list `{site.name}`, write {written}. Otherwise leave the call as it is."

    # --- add -------------------------------------------------------------

    def _added(self, site: _Site, child: CatalogField) -> _Rewrite | str:
        argument = _only_argument(site.call)
        if argument is None:
            return f"{_ONE_ARGUMENT} Write `{self._list(site)}.append(...)` for each new child."
        if isinstance(argument, ast.List):
            if not argument.elts:
                return self._cleared(site)
            reason = self.new_children.why_not_all(
                argument, child.target, site.func.value
            )
            method = "extend"
        else:
            reason = self.new_children.why_not(argument, child.target, site.func.value)
            method = "append"
        if reason is not None:
            return f"{reason} `{site.func.attr}` updated a child already in the list, and an empty list removed every child. Delete the call when it adds nothing, or write `{self._list(site)}.append(...)` for each new child."
        return self._whole(site, [self._renamed(site, method)])

    def _cleared(self, site: _Site) -> _Rewrite | str:
        if self._holds_comment(site):
            return _DROPS_COMMENT
        start, end = self._method_start(site), self.source.end(site.call)
        return self._whole(site, [Edit(start, end, f"{site.name}.clear()")])

    # --- remove ----------------------------------------------------------

    def _removed(self, site: _Site, ref: ClassRef) -> _Rewrite | str:
        children = self._list(site)
        argument = _only_argument(site.call)
        if argument is None:
            return (
                f"{_ONE_ARGUMENT} Write `{children}.remove(...)` for each child to go."
            )
        raises = [
            (
                codes.CHILD_REMOVE_RAISES_IF_ABSENT,
                f"`{children}.remove(...)` raises `ValueError` for a child not in the list, and `{site.func.attr}` did nothing. Check that the list holds the child first when it can be absent.",
            )
        ]
        if not isinstance(argument, ast.List):
            if self._gives_list(argument, site.name):
                return f"`{self._text(argument)}` can be a list or another collection, and `remove` takes one child. Write one `{children}.remove(...)` for each child, inside `with atomic_change(<aggregate>)` when it checks an invariant on the list."
            return self._whole(site, [self._renamed(site, "remove")], raises)
        elements = self._distinct(argument.elts)
        if not elements:
            return "the list is empty, so the call removes no child. Delete it."
        if len(elements) > 1 and self._defers_checks(site.call):
            return f"an `atomic_change` block or an `@apply` handler around this call can defer the invariant checks already, and a `with` block inside it would run them when it ends. Write one `{children}.remove(...)` for each child, with no `with` block of its own."
        if isinstance(argument.elts[0], ast.Starred) or len(elements) > 1:
            reason = self._why_not_in_turn(site, ref, elements)
            if reason is not None:
                return f"{reason} Write one `{children}.remove(...)` for each child, inside `with atomic_change(<aggregate>)` when it checks an invariant on the list."
        if self._holds_comment(site):
            return _DROPS_COMMENT
        if len(elements) == 1:
            return self._whole(site, self._in_turn(site, elements, ""), raises)
        return self._in_block(site, elements, raises)

    def _why_not_in_turn(
        self, site: _Site, ref: ClassRef, elements: list[ast.expr]
    ) -> str | None:
        """Return why the removals cannot run one after the other in a block."""
        if not self._stands_alone(site.call):
            return "a call that removes several children becomes a `with` block, which needs the call to be a statement on lines of its own, with no parentheses around it."
        if not isinstance(site.func.value, ast.Name):
            return (
                "`atomic_change` takes an aggregate, and this receiver is not a name."
            )
        if self.classes.kind(ref) != "Aggregate":
            return f"`atomic_change` takes an aggregate, and `{ref.name}` is not one."
        if not all(self._reads_once(each) for each in elements):
            return "each `remove` changes the list before Python reads the next child, and one of these is no plain name."
        return self._why_not_bound("protean", "atomic_change", site.call)

    def _defers_checks(self, call: ast.Call) -> bool:
        """Return whether code around ``call`` can hold back the invariant checks of an aggregate."""
        blocks = (
            item.context_expr
            for each in self._around(call)
            if isinstance(each, (ast.With, ast.AsyncWith))
            for item in each.items
        )
        decorators = (
            decorator
            for function in self.scope.enclosing_functions(call)
            for decorator in getattr(function, "decorator_list", [])
        )
        return any(self._is_protean(each, "atomic_change") for each in blocks) or any(
            self._is_protean(each, "apply") for each in decorators
        )

    def _is_protean(self, expression: ast.expr, name: str) -> bool:
        """Return whether ``expression`` is Protean's ``name``, or a call of it."""
        named = expression.func if isinstance(expression, ast.Call) else expression
        path = self.scope.import_path(named, named) or ""
        return path.startswith("protean.") and path.endswith(f".{name}")

    def _around(self, node: ast.AST) -> Iterator[ast.AST]:
        """Yield each node around ``node`` in its function, innermost first."""
        current = self.source.parents.get(node)
        while current is not None and not isinstance(current, FUNCTIONS):
            yield current
            current = self.source.parents.get(current)

    def _stands_alone(self, call: ast.Call) -> bool:
        """Return whether ``call`` is a statement on lines of its own, with no parentheses around it."""
        source = self.source
        statement = source.parents[call]
        return (
            isinstance(statement, ast.Expr)
            and source.fills_lines(statement)
            and source.start(statement) == source.start(call)
            and source.end(statement) == source.end(call)
        )

    def _reads_once(self, element: ast.expr) -> bool:
        """Return whether an earlier ``remove`` leaves the value of ``element`` as it is."""
        if isinstance(element, ast.Name):
            return True
        if not (
            isinstance(element, ast.Attribute)
            and isinstance(element.value, ast.Name)
            and element.value.id == "self"
        ):
            return False
        owner = self.tracer.trace(element.value).ref
        lineage = [owner, *self.classes.ancestors(owner)] if owner is not None else []
        return not any(
            isinstance(statement, FUNCTIONS[:2]) and statement.name == element.attr
            for each in lineage
            for statement in each.cls.body
        )

    def _distinct(self, elements: list[ast.expr]) -> list[ast.expr]:
        """Return ``elements`` without each repeat that is sure to give the same child."""
        found: dict[object, ast.expr] = {}
        for each in elements:
            key = tuple(dotted(each)) if self._reads_once(each) else each
            found.setdefault(key, each)
        return list(found.values())

    def _in_turn(
        self,
        site: _Site,
        elements: list[ast.expr],
        between: str,
    ) -> list[Edit]:
        """Return the edits that remove each of ``elements``, with ``between`` before each later call."""
        source = self.source
        call = f"{between}{self._list(site)}.remove("
        start = self._method_start(site)
        edits = [
            Edit(start, source.start(elements[0]), f"{site.name}.remove("),
            *(
                Edit(source.end(before), source.start(after), f"){call}")
                for before, after in pairwise(elements)
            ),
            Edit(source.end(elements[-1]), source.end(site.call), ")"),
        ]
        return edits

    def _in_block(
        self,
        site: _Site,
        elements: list[ast.expr],
        raises: list[tuple[str, str]],
    ) -> _Rewrite:
        """Return the ``atomic_change`` block that removes each of ``elements``."""
        self._need("protean", "atomic_change", site.call)
        source = self.source
        newline = f"{source.newline}{_deeper(source.indent(site.call.lineno))}"
        header = f"with atomic_change({source.segment(site.func.value)}):{newline}"
        start, end = source.start(site.call), source.end(site.call)
        edits = [
            Edit(start, start, header),
            *self._in_turn(site, elements, newline),
        ]
        return _Rewrite(edits, start, end, raises)

    def _gives_list(
        self, expression: ast.expr, name: str, seen: frozenset[str] = frozenset()
    ) -> bool:
        """Return whether ``expression`` can be a list or another collection.

        The source shows a list. A collection of another type counts only when an
        annotation declares it.
        """
        if isinstance(expression, (ast.List, ast.ListComp)):
            return True
        if isinstance(expression, ast.Subscript):
            return isinstance(expression.slice, ast.Slice)
        if isinstance(expression, ast.Call):
            return self._call_gives_list(expression, name, seen)
        if isinstance(expression, ast.Attribute):
            return self._is_child_list(
                expression.value, expression.attr, name
            ) or self._declares_list(expression)
        if not isinstance(expression, ast.Name) or expression.id in seen:
            return any(
                self._gives_list(each, name, seen) for each in _outcomes(expression)
            )
        bound = self.tracer.shown_bindings(expression)
        return any(
            self._annotates_list(self.module, each.annotation, each.node)
            if each.annotation is not None
            else each.value is not None
            and self._gives_list(each.value, name, seen | {expression.id})
            for each in bound
        )

    def _call_gives_list(self, call: ast.Call, name: str, seen: frozenset[str]) -> bool:
        func = call.func
        if self._declares_list(func):
            return True
        if isinstance(func, ast.Name):
            return func.id in {"list", "sorted"}
        if not isinstance(func, ast.Attribute):
            return False
        if func.attr == "copy":
            return self._gives_list(func.value, name, seen)
        return func.attr.startswith("filter_") and self._is_child_list(
            func.value, func.attr.removeprefix("filter_"), name
        )

    def _is_child_list(self, owner: ast.expr, attribute: str, name: str) -> bool:
        """Return whether ``attribute`` of ``owner`` can be a child list.

        For an owner that the source does not trace, the answer covers ``name``, the
        list of the call, and each child list that the module knows.
        """
        ref = self.tracer.trace(owner).ref
        if ref is not None:
            return attribute in self.tracer.children(ref)
        return attribute in {name, *self.tracer.known_children}

    def _declares_list(self, expression: ast.expr) -> bool:
        """Return whether an annotation gives ``expression``, or a call of it, a collection."""
        if not dotted(expression):
            return False
        for module, node in self._declarations(expression):
            annotation = (
                node.returns
                if isinstance(node, FUNCTIONS[:2])
                else getattr(node, "annotation", None)
            )
            if annotation is not None and self._annotates_list(
                module, annotation, node
            ):
                return True
        return False

    def _declarations(
        self, expression: ast.expr
    ) -> list[tuple[ModuleContext, ast.stmt]]:
        """Return the statements that declare ``expression``, with their modules.

        An attribute of an object whose class the source shows is declared in that
        class or in one that it extends.
        """
        owner = (
            self.tracer.trace(expression.value).ref
            if isinstance(expression, ast.Attribute)
            else None
        )
        if owner is None:
            fields = self.classes.fields
            found = fields.bindings(self.module, expression, expression)
            return [
                (each.module, each.node)
                for each in found
                if each.module is not None and isinstance(each.node, ast.stmt)
            ]
        name = dotted(expression)[-1]
        return [
            (each.module, statement)
            for each in [owner, *self.classes.ancestors(owner)]
            for statement, names in class_bindings(each.cls)
            if name in names
        ][:1]

    def _annotates_list(
        self, module: ModuleContext, annotation: ast.expr, at: ast.AST
    ) -> bool:
        while not isinstance(at, ast.stmt):
            at = module.source.parents[at]
        return self.catalog.shapes.read(module, annotation, at).collection

    # --- filter and get_one_from -----------------------------------------

    def _filtered(self, site: _Site, child: CatalogField) -> _Rewrite | str:
        reason = self._why_no_condition(site, child)
        if reason is not None:
            return f"{reason} Write `[c for c in {self._list(site)} if ...]`."
        start = self.source.start(site.call)
        if not site.call.keywords:
            reason = self._why_not_builtin(["list"], site.call)
            if reason is not None:
                return f"{reason} Copy `{self._list(site)}` by hand."
            method, end = self._method_start(site), self.source.end(site.call)
            edits = [self._opening(site, "list("), Edit(method, end, f"{site.name})")]
            return self._whole(site, edits)
        variable = _variable(site.call)
        return self._whole(
            site,
            [
                Edit(start, start, f"[{variable} for {variable} in "),
                *self._conditions(site, variable, "]"),
            ],
        )

    def _looked_up(self, site: _Site, child: CatalogField) -> _Rewrite | str:
        by_hand = f"Write `next((c for c in {self._list(site)} if ...), None)` in an assignment, and raise `ObjectNotFoundError` when it gives `None`."
        statement = self.source.parents[site.call]
        if not (
            isinstance(statement, ast.Assign)
            and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)
            and self.source.fills_lines(statement)
        ):
            return f"the check for a missing child needs a statement after this call. The rewrite covers only `<name> = <call>` on lines of its own. {by_hand}"
        builtins = ["next"] if site.call.keywords else ["next", "iter"]
        reason = (
            self._why_no_condition(site, child)
            or self._why_earlier_value(statement.targets[0])
            or self._why_not_builtin(builtins, site.call)
            or self._why_not_bound(
                "protean.exceptions", "ObjectNotFoundError", site.call
            )
        )
        if reason is not None:
            return f"{reason} {by_hand}"
        self._need("protean.exceptions", "ObjectNotFoundError", site.call)
        return _Rewrite(
            [*self._first(site), self._raise_when_none(statement)],
            self.source.start(statement),
            self.source.line_start((statement.end_lineno or statement.lineno) + 1),
            [
                (
                    codes.CHILD_LOOKUP_RETURNS_FIRST,
                    f"When several children match, this now returns the first one, and `{site.func.attr}` raised `TooManyObjectsError`. Count the matches first when more than one is an error.",
                )
            ],
        )

    def _why_earlier_value(self, target: ast.Name) -> str | None:
        """Return why code can read ``target`` after a lookup that finds no child.

        The old call left the earlier value in place, and the new one assigns ``None``.
        """
        around = list(self._around(target))
        shared = any(
            isinstance(node, (ast.Global, ast.Nonlocal)) and target.id in node.names
            for function in self.scope.enclosing_functions(target)[:1]
            for node in ast.walk(function)
        )
        bindings = self.tracer.bindings(target)
        earlier = (
            bindings is None
            or len(bindings) > 1
            or any(isinstance(each, _LOOPS) for each in around)
        )
        if shared or (earlier and any(_can_catch(each) for each in around)):
            return f"when no child matches, `{target.id}` kept any earlier value, and the new code sets it to `None` before it raises. Code that runs after the error can read that value."
        return None

    def _first(self, site: _Site) -> list[Edit]:
        """Return the edits that read the first match, or ``None`` when there is none."""
        if not site.call.keywords:
            method, end = self._method_start(site), self.source.end(site.call)
            return [
                self._opening(site, "next(iter("),
                Edit(method, end, f"{site.name}), None)"),
            ]
        variable = _variable(site.call)
        return [
            self._opening(site, f"next(({variable} for {variable} in "),
            *self._conditions(site, variable, "), None)"),
        ]

    def _opening(self, site: _Site, text: str) -> Edit:
        """Return the edit that writes ``text`` before the call, apart from a keyword that touches it."""
        start = self.source.start(site.call)
        before = self.source.text[start - 1 : start]
        return Edit(start, start, f" {text}" if before.isalnum() else text)

    def _raise_when_none(self, statement: ast.Assign) -> Edit:
        """Return the edit that raises after ``statement`` when no child matched."""
        source = self.source
        indent = source.indent(statement.lineno)
        lines = [
            f"{indent}if {source.segment(statement.targets[0])} is None:",
            f'{_deeper(indent)}raise ObjectNotFoundError("{_NOT_FOUND}")',
        ]
        text = "".join(f"{line}{source.newline}" for line in lines)
        return insert_after(source, statement.end_lineno or statement.lineno, text)

    def _conditions(self, site: _Site, variable: str, closing: str) -> list[Edit]:
        """Return the edits that turn each keyword into a condition on ``variable``."""
        source = self.source
        keywords = site.call.keywords
        first = keywords[0]
        edits = [
            Edit(
                self._method_start(site),
                source.start(first.value),
                f"{site.name} if {variable}.{first.arg} == ",
            )
        ]
        edits.extend(
            Edit(
                source.end(before.value),
                source.start(after.value),
                f" and {variable}.{after.arg} == ",
            )
            for before, after in pairwise(keywords)
        )
        edits.append(
            Edit(source.end(keywords[-1].value), source.end(site.call), closing)
        )
        return edits

    def _why_no_condition(self, site: _Site, child: CatalogField) -> str | None:
        """Return why the keywords of ``site`` do not become conditions on each child."""
        call = site.call
        if call.args:
            return f"`{site.func.attr}` takes only keyword arguments."
        if any(keyword.arg is None for keyword in call.keywords):
            return "the source does not show which attributes `**` names."
        if call.keywords and any(
            isinstance(node, ast.NamedExpr) for node in ast.walk(site.func.value)
        ):
            return f"Python refuses a `:=` in the list that a comprehension reads, as in `{self._text(site.func.value)}`. Assign the value on a line of its own first."
        for keyword in call.keywords:
            if not _is_plain(keyword.value):
                return f"the comprehension would run `{self._text(keyword.value)}` once for each child. Assign it to a name first."
            reason = self._why_not_compared(site, child, str(keyword.arg))
            if reason is not None:
                return reason
        if self._in_class_body(call):
            return (
                "a comprehension in a class body does not see the names of the class."
            )
        if self._holds_comment(site):
            return _DROPS_COMMENT
        return None

    def _in_class_body(self, call: ast.Call) -> bool:
        """Return whether ``call`` runs in the scope of a class."""
        scope = self.source.parents.get(call)
        while scope is not None and not isinstance(scope, (*FUNCTIONS, ast.ClassDef)):
            scope = self.source.parents.get(scope)
        return isinstance(scope, ast.ClassDef)

    def _why_not_compared(
        self, site: _Site, child: CatalogField, name: str
    ) -> str | None:
        """Return why ``==`` can differ from the old comparison of the child field ``name``."""
        held = self._item_types(child, name)
        unknown = sorted(held - _NO_TIMES - _TIMES)
        advice = f"`{site.func.attr}` read a `datetime` with no time zone as UTC, and text as a `datetime`. A comparison does neither. Compare with `datetime` objects that have a time zone."
        if held & _TIMES:
            return f"`{name}` is a collection that holds `datetime` values. {advice}"
        if unknown:
            return f"the command does not know whether `{unknown[0]}`, in the type of `{name}`, holds a `datetime`. When it does not, write the comparison by hand. In a collection of `datetime` values, {advice}"
        return None

    def _item_types(self, child: CatalogField, name: str) -> set[str]:
        """Return each name in the type of the child field ``name`` when it is a collection."""
        if child.target is None:
            return set()
        declared = self.catalog.fields(child.target).get(name)
        if declared is None or declared.role is not Role.CONTAINER:
            return set()
        held: list[ast.expr] = [
            declared.arguments[each]
            for each in ("content_type", "value_type")
            if each in declared.arguments
        ]
        if not declared.old and isinstance(declared.statement, ast.AnnAssign):
            held.append(declared.statement.annotation)
        return {name for expression in held for name in _type_names(expression)}

    # --- reserved names --------------------------------------------------

    def _reserves(self, ref: ClassRef, site: _Site) -> bool:
        """Return whether ``self`` calls a helper of a ``reserved`` name that no class defines."""
        if site.prefix not in {"add_", "remove_"}:
            return False
        if self.tracer.self_class(site.func.value) is None:
            return False
        lineage = [ref, *self.classes.ancestors(ref)]
        if any(
            isinstance(statement, FUNCTIONS[:2]) and statement.name == site.func.attr
            for each in lineage
            for statement in each.cls.body
        ):
            return False
        options = (
            self.classes.elements(each.module).option(each.cls, "reserved")
            for each in lineage
        )
        reserved = next((option for option in options if option is not None), None)
        return site.name in _literal_names(reserved)

    def _reserved(self, site: _Site) -> _Rewrite | str:
        children = self._list(site)
        argument = _only_argument(site.call)
        method = "append" if site.prefix == "add_" else "remove"
        if argument is None:
            return f"{_ONE_ARGUMENT} Write `{children}.{method}(...)` for each child."
        if not isinstance(argument, ast.List):
            return self._whole(site, [self._renamed(site, method)])
        if method == "append":
            if not argument.elts:
                return self._cleared(site)
            return self._whole(site, [self._renamed(site, "extend")])
        elements = self._distinct(argument.elts)
        if not elements:
            return "the list is empty, so the call removes no child. Delete it."
        by_hand = f"Write `{children}.remove(...)` for each child."
        if any(isinstance(each, ast.Starred) for each in elements):
            return f"the source does not show which children `*` unpacks. {by_hand}"
        paths = [tuple(dotted(each)) for each in elements if dotted(each)]
        if len(set(paths)) < len(paths):
            return f"the list names one attribute twice, and each read can give another child. {by_hand}"
        if len(elements) > 1 and not self._stands_alone(site.call):
            return f"one `remove` for each child needs a statement on lines of its own, with no parentheses around it. {by_hand}"
        if self._holds_comment(site):
            return _DROPS_COMMENT
        between = f"{self.source.newline}{self.source.indent(site.call.lineno)}"
        return self._whole(site, self._in_turn(site, elements, between))

    # --- imports ---------------------------------------------------------

    def _bound_already(self, name: str, at: ast.Call) -> bool:
        """Return whether an import of Protean binds ``name`` where ``at`` reads it."""
        path = self.scope.import_path(ast.Name(name), at)
        return (
            path is not None
            and path.split(".")[0] == "protean"
            and path.endswith(f".{name}")
            and name not in self.scope.conditional_imports
            and all(s.lineno < at.lineno for s in self.scope.bindings(name, at))
        )

    def _why_not_bound(self, module: str, name: str, at: ast.Call) -> str | None:
        """Return why the rewrite cannot import ``name`` from ``module`` for ``at``."""
        if self._bound_already(name, at) or not (
            self.scope.is_local(name, at) or self.scope.bindings(name, at)
        ):
            return None
        return f"the rewrite needs `{name}` from `{module}`, and this module binds that name itself."

    def _why_not_builtin(self, names: list[str], at: ast.Call) -> str | None:
        """Return why the rewrite cannot call one of the builtins ``names`` at ``at``."""
        hidden = next((name for name in names if self.tracer.hides(name, at)), None)
        if hidden is None:
            return None
        return f"the rewrite needs Python's `{hidden}`, and this module binds that name itself."

    def _need(self, module: str, name: str, at: ast.Call) -> None:
        if not self._bound_already(name, at):
            self.changes.require(module, name)


def _only_argument(call: ast.Call) -> ast.expr | None:
    """Return the one positional argument of ``call``, or ``None`` for any other arguments."""
    if len(call.args) != 1 or call.keywords or isinstance(call.args[0], ast.Starred):
        return None
    return call.args[0]


def _is_plain(value: ast.expr) -> bool:
    """Return whether ``value`` is a literal, a name or a dotted name."""
    if dotted(value):
        return True
    try:
        ast.literal_eval(value)
    except (TypeError, ValueError):
        return False
    return True


def _outcomes(expression: ast.expr) -> list[ast.expr]:
    """Return the expressions whose value ``expression`` can give or join into its own."""
    if isinstance(expression, ast.IfExp):
        return [expression.body, expression.orelse]
    if isinstance(expression, ast.BoolOp):
        return expression.values
    if isinstance(expression, ast.BinOp) and isinstance(
        expression.op, (ast.Add, ast.Mult)
    ):
        return [expression.left, expression.right]
    if isinstance(expression, ast.NamedExpr):
        return [expression.value]
    return []


def _can_catch(node: ast.AST) -> bool:
    """Return whether ``node`` is a block that can stop an exception raised inside it."""
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return any(
            isinstance(item.context_expr, ast.Call)
            and not _CATCHING.isdisjoint(dotted(item.context_expr.func)[-1:])
            for item in node.items
        )
    return isinstance(node, (ast.Try, ast.TryStar))


def _type_names(expression: ast.expr) -> set[str]:
    """Return each name in a type, those inside a quoted type included."""
    found: set[str] = set()
    for node in ast.walk(expression):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            parsed = quoted_expression(node.value)
            found |= {node.value} if parsed is None else _type_names(parsed)
    return found


def _variable(call: ast.Call) -> str:
    """Return the first of ``c``, ``c1``, ``c2`` and so on that no argument of ``call`` uses."""
    used = {
        node.id
        for keyword in call.keywords
        for node in ast.walk(keyword.value)
        if isinstance(node, ast.Name)
    }
    names: Iterator[str] = (f"c{number or ''}" for number in count())
    return next(name for name in names if name not in used)


def _literal_names(option: ast.expr | None) -> set[str]:
    """Return the text of a string, or of each string in a list, tuple or set literal."""
    if isinstance(option, (ast.List, ast.Tuple, ast.Set)):
        return {name for each in option.elts for name in _literal_names(each)}
    if isinstance(option, ast.Constant) and isinstance(option.value, str):
        return {option.value}
    return set()


def _deeper(indent: str) -> str:
    """Return ``indent`` with one more level, in the characters it already uses."""
    return f"{indent}\t" if "\t" in indent else f"{indent}    "
