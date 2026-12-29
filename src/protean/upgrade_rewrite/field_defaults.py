"""Sort old field defaults into values and factories from source alone."""

from __future__ import annotations

import ast
import builtins
from collections.abc import Mapping
from dataclasses import dataclass

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.field_names import resolve_field, resolve_new
from protean.upgrade_rewrite.field_types import (
    EnumInfo,
    EnumResolver,
    single_top_level_bindings,
)
from protean.upgrade_rewrite.source import Edit

MISSING = object()
_FACTORY_MODULES = {"datetime", "uuid"}
_FACTORY_PATHS = {
    ("datetime", "date"),
    ("datetime", "date", "today"),
    ("datetime", "datetime"),
    ("datetime", "datetime", "now"),
    ("datetime", "datetime", "today"),
    ("datetime", "datetime", "utcnow"),
    ("datetime", "time"),
    ("datetime", "timedelta"),
    ("datetime", "timezone"),
    ("datetime", "tzinfo"),
    ("uuid", "uuid1"),
    ("uuid", "uuid4"),
}
_VALUE_PATHS = {
    ("datetime", "date", "max"),
    ("datetime", "date", "min"),
    ("datetime", "date", "resolution"),
    ("datetime", "datetime", "max"),
    ("datetime", "datetime", "min"),
    ("datetime", "datetime", "resolution"),
    ("datetime", "time", "max"),
    ("datetime", "time", "min"),
    ("datetime", "time", "resolution"),
    ("datetime", "timezone", "utc"),
    ("uuid", "NAMESPACE_DNS"),
    ("uuid", "NAMESPACE_OID"),
    ("uuid", "NAMESPACE_URL"),
    ("uuid", "NAMESPACE_X500"),
}


# The methods that `_reads` accepts on a map or a list of targets. Each one changes
# nothing and returns none of the lists in the map.
_READING_METHODS = {"count", "index", "keys"}


def _assigned_values(
    module: ModuleContext, trusted: frozenset[str]
) -> dict[str, ast.expr]:
    """Return the expression that a module-level assignment gives each trusted name."""
    values: dict[str, ast.expr] = {}
    for statement in module.source.tree.body:
        targets: list[ast.expr] = []
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        value = getattr(statement, "value", None)
        for target in targets:
            if value is not None and isinstance(target, ast.Name):
                values[target.id] = value
    return {name: value for name, value in values.items() if name in trusted}


def _is_literal(expression: ast.expr) -> bool:
    try:
        ast.literal_eval(expression)
    except (ValueError, TypeError):
        return False
    return True


@dataclass(frozen=True)
class DefaultNames:
    """The module-level names of one module that a field default can read."""

    # The names bound once, by a top-level statement.
    trusted: frozenset[str]
    # The trusted names of functions and classes.
    callables: frozenset[str]
    # The trusted names that a module-level assignment binds, with the expression.
    assigned: Mapping[str, ast.expr]
    # The assigned names whose expression is a literal.
    literals: Mapping[str, ast.expr]
    # The mutable literal names read anywhere other than as a ``default=``.
    shared: frozenset[str]


def default_names(module: ModuleContext) -> DefaultNames:
    """Return the module-level names of ``module`` that a field default can read."""
    scope = module.scope
    if scope.default_names is None:
        scope.default_names = _read_default_names(module)
    return scope.default_names


def _read_default_names(module: ModuleContext) -> DefaultNames:
    trusted = single_top_level_bindings(module.source, module.project)
    callables = frozenset(
        statement.name
        for statement in module.source.tree.body
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and statement.name in trusted
    )
    assigned = _assigned_values(module, trusted)
    literals = {name: value for name, value in assigned.items() if _is_literal(value)}
    shared = _shared_mutable_names(module, literals)
    return DefaultNames(trusted, callables, assigned, literals, shared)


class DefaultSorter:
    """Classify the default and the states of one field without evaluating application expressions.

    ``statement`` declares the field. A name that its class body or a function
    around it binds is not the module's name.
    """

    def __init__(self, module: ModuleContext, statement: ast.stmt) -> None:
        self.module = module
        self.statement = statement
        names = default_names(module)
        self.trusted = names.trusted
        self.callables = names.callables
        self.enums = EnumResolver(module)
        self.assigned = names.assigned
        self.literals = names.literals
        self.shared = names.shared

    def sort(
        self, expression: ast.expr, enum: EnumInfo | None
    ) -> tuple[str, bool] | None:
        """Return ``(source, is_factory)``, or ``None`` when source is ambiguous."""
        if enum is not None:
            member = self._enum_member(expression, enum)
            return (member, False) if member is not None else None
        if self._hidden(expression):
            return None
        named_display = self._named_display(expression)
        if named_display is not None:
            assert isinstance(expression, ast.Name)
            if expression.id in self.shared:
                return None
            return self._display(named_display)
        if isinstance(expression, (ast.List, ast.Dict, ast.Set)):
            return self._display(expression)
        if isinstance(expression, ast.Lambda):
            return self.module.source.segment(expression), True
        if _empty_set_call(expression):
            return "set", True
        if (
            self._readable_enum_member(expression)
            or self.literal(expression) is not MISSING
        ):
            return self.module.source.segment(expression), False
        return self._factory(expression)

    def _factory(self, expression: ast.expr) -> tuple[str, bool] | None:
        """Return ``(source, is_factory)`` of a function, a class or a known module attribute."""
        if isinstance(expression, ast.Name) and (
            expression.id in self.callables or _builtin_type(expression.id)
        ):
            return expression.id, True
        factory = self._factory_binding(expression)
        if factory is not None:
            return self.module.source.segment(expression), factory
        return None

    def _named_display(self, expression: ast.expr) -> ast.expr | None:
        if not isinstance(expression, ast.Name):
            return None
        value = self.literals.get(expression.id)
        return value if isinstance(value, (ast.List, ast.Dict, ast.Set)) else None

    def _display(self, expression: ast.expr) -> tuple[str, bool]:
        """Return a fresh factory for a list, dict or set display."""
        factory = {ast.List: "list", ast.Dict: "dict", ast.Set: "set"}[type(expression)]
        if _empty(expression):
            return factory, True
        return f"lambda: {self.module.source.segment(expression)}", True

    def _readable_enum_member(self, expression: ast.expr) -> bool:
        """Return whether ``expression`` is a member of an Enum the project reads."""
        if not isinstance(expression, ast.Attribute):
            return False
        enum = self.enums.resolve(expression.value)
        return enum is not None and expression.attr in enum.members

    def _enum_member(self, expression: ast.expr, enum: EnumInfo) -> str | None:
        """Return the source of the member that ``expression`` holds or whose value it holds."""
        found = self._member_of(expression, enum)
        if found is None:
            return None
        name, holds_member = found
        if holds_member:
            return self.module.source.segment(expression)
        return f"{enum.annotation}.{name}"

    def _member_of(
        self, expression: ast.expr, enum: EnumInfo
    ) -> tuple[str, bool] | None:
        """Return the name of a member, and whether ``expression`` holds the member itself.

        ``False`` means that it holds the member's value.
        """
        if isinstance(expression, ast.Name):
            held = self._assigned_to(expression)
            if held is None or isinstance(held, ast.Name):
                return None
            return self._member_of(held, enum)
        name = self._named_member(expression, enum)
        if name is not None:
            return name, True
        if isinstance(expression, ast.Attribute) and expression.attr == "value":
            name = self._named_member(expression.value, enum)
            return (name, False) if name is not None else None
        value = self.literal(expression)
        return next(
            (
                (name, False)
                for name, member_value in enum.members.items()
                if value is not MISSING and member_value == value
            ),
            None,
        )

    def _named_member(self, expression: ast.expr, enum: EnumInfo) -> str | None:
        """Return the member that a dotted name such as ``OrderStatus.DRAFT`` ends in."""
        if (
            not isinstance(expression, ast.Attribute)
            or expression.attr not in enum.members
        ):
            return None
        holder = expression.value
        if self.module.source.segment(holder) == enum.annotation:
            return expression.attr
        found = None if self._hidden(holder) else self.enums.resolve(holder)
        same = found is not None and found.cls is enum.cls
        return expression.attr if same else None

    def transition_map(self, expression: ast.expr, enum: EnumInfo) -> str | None:
        """Return the source of a ``transitions`` map with each state as a member.

        ``None`` means that the source does not show each state to be a member or
        the value of one, that a state to rewrite holds a comment or sits outside
        the call, or that the module can change a map or list it names.
        """
        if self.is_none(expression):
            return self.module.source.segment(expression)
        edits = self._map_edits(expression, enum)
        if edits is None:
            return None
        source = self.module.source
        text = source.apply(edits, source.start(expression), source.end(expression))
        return f"({text})" if isinstance(expression, ast.NamedExpr) else text

    def _map_edits(self, expression: ast.expr, enum: EnumInfo) -> list[Edit] | None:
        """Return the edits that make each state of a map a member, or ``None`` when unsettled."""
        if not isinstance(expression, ast.Dict):
            held = self._unedited(expression)
            return [] if held and self._map_edits(held, enum) == [] else None
        edits: list[Edit] = []
        for key, targets in zip(expression.keys, expression.values, strict=True):
            if key is None:
                found = self._map_edits(targets, enum)
            else:
                states = self._state_edits(key, enum)
                follow = self._target_edits(targets, enum)
                found = None if states is None or follow is None else states + follow
            if found is None:
                return None
            edits.extend(found)
        return edits

    def _target_edits(self, expression: ast.expr, enum: EnumInfo) -> list[Edit] | None:
        """Return the edits that make each target a member, or ``None`` when unsettled."""
        if not isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
            held = self._unedited(expression)
            return [] if held and self._target_edits(held, enum) == [] else None
        edits: list[Edit] = []
        for state in expression.elts:
            found = (
                self._target_edits(state.value, enum)
                if isinstance(state, ast.Starred)
                else self._state_edits(state, enum)
            )
            if found is None:
                return None
            edits.extend(found)
        return edits

    def _state_edits(self, state: ast.expr, enum: EnumInfo) -> list[Edit] | None:
        """Return the edit that makes ``state`` a member, if it needs one, or ``None`` when unsettled."""
        member = self._enum_member(state, enum)
        source = self.module.source
        if member is None or member == source.segment(state):
            return None if member is None else []
        start, end = source.start(state), source.end(state)
        return None if source.holds_comment(start, end) else [Edit(start, end, member)]

    def _unedited(self, expression: ast.expr) -> ast.expr | None:
        """Return the display that a name or a ``:=`` holds, whose own source must stay as it is."""
        if isinstance(expression, ast.NamedExpr):
            return expression.value if self._only_read(expression.target.id) else None
        if not isinstance(expression, ast.Name):
            return None
        held = self._assigned_to(expression)
        if isinstance(held, ast.Name) or held is None:
            return None
        return held if self._only_read(expression.id) else None

    def _only_read(self, name: str) -> bool:
        """Return whether each use of ``name`` in the module leaves its object and items unchanged.

        A use through another name that the module gives the object counts too. A
        use that the source does not prove, such as an argument of a function,
        returns ``False``. A change in another module, or through an attribute of
        the class that holds the name, is not found.
        """
        names = [name]
        for each in names:
            for node in ast.walk(self.module.source.tree):
                if not (isinstance(node, ast.Name) and node.id == each):
                    continue
                aliases = self._aliases(node)
                if aliases is None:
                    return False
                names.extend(alias for alias in aliases if alias not in names)
        return True

    def _aliases(self, name: ast.Name) -> list[str] | None:
        """Return the names that this use gives the object, or ``None`` when it can change the object.

        A statement that assigns ``name`` gives the object its other targets too.
        """
        parents = self.module.source.parents
        used: ast.AST = name
        parent = parents[used]
        assigns = isinstance(parent, (ast.Assign, ast.NamedExpr))
        if not isinstance(name.ctx, ast.Load) and not assigns:
            return None if isinstance(parent, ast.AugAssign) else []
        targets: list[ast.expr] = []
        while _passes_on(used, parent):
            if isinstance(parent, ast.NamedExpr):
                targets.append(parent.target)
            used, parent = parent, parents[parent]
        if isinstance(parent, ast.Assign):
            targets.extend(parent.targets)
        elif isinstance(parent, ast.AnnAssign):
            targets.append(parent.target)
        elif not self._reads(used, parent):
            return None
        names = [target.id for target in targets if isinstance(target, ast.Name)]
        return names if len(names) == len(targets) else None

    def _reads(self, used: ast.AST, parent: ast.AST) -> bool:
        """Return whether ``parent`` reads ``used`` and keeps no reference to it or to a list in it."""
        if isinstance(parent, ast.Attribute):
            return parent.attr in _READING_METHODS
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)):
            return parent.iter is used
        if isinstance(parent, ast.keyword):
            call = self.module.source.parents[parent]
            return (
                parent.arg == "transitions"
                and isinstance(call, ast.Call)
                and bool(
                    resolve_field(self.module, call.func)
                    or resolve_new(self.module, call.func)
                )
            )
        return isinstance(parent, (ast.Compare, ast.Starred))

    def _assigned_to(self, name: ast.Name) -> ast.expr | None:
        """Return the expression that one module-level statement gives ``name``."""
        return None if self._hidden(name) else self.assigned.get(name.id)

    def _hidden(self, expression: ast.expr) -> bool:
        """Return whether the class body or a function around the field binds the first name of a dotted name."""
        parts = _dotted(expression)
        scope = self.module.scope
        return bool(parts) and (
            scope.is_local(parts[0], self.statement)
            or scope.class_around_binds(parts[0], self.statement)
        )

    def is_none(self, expression: ast.expr) -> bool:
        """Return whether an expression is a literal ``None`` or names one."""
        return self.literal(expression) is None

    def is_empty_text(self, expression: ast.expr) -> bool:
        """Return whether an expression is a literal ``""`` or names one."""
        return self.literal(expression) == ""

    def literal(self, expression: ast.expr) -> object:
        """Return the value of a literal or of a name that holds one, or ``MISSING``."""
        if (
            isinstance(expression, ast.Name)
            and expression.id in self.literals
            and not self._hidden(expression)
        ):
            expression = self.literals[expression.id]
        try:
            return ast.literal_eval(expression)
        except (ValueError, TypeError):
            return MISSING

    def _factory_binding(self, expression: ast.expr) -> bool | None:
        """Return whether an imported path is a known factory or value."""
        parts = _dotted(expression)
        if not parts:
            return None
        root = parts[0]
        if root not in self.trusted:
            return None
        imported = self.module.scope.imported.get(root)
        if imported is not None and not imported[1] and imported[0] in _FACTORY_MODULES:
            path = (imported[0], imported[2], *parts[1:])
        elif self.module.scope.modules.get(root) in _FACTORY_MODULES:
            path = (self.module.scope.modules[root], *parts[1:])
        else:
            return None
        if path in _FACTORY_PATHS:
            return True
        if path in _VALUE_PATHS:
            return False
        return None


def _passes_on(used: ast.AST, parent: ast.AST) -> bool:
    """Return whether the value of ``parent`` is ``used``, an item of it, or a dict that holds it."""
    if isinstance(parent, ast.Subscript):
        return parent.value is used and isinstance(parent.ctx, ast.Load)
    if isinstance(parent, ast.Dict):
        return used in parent.values
    return isinstance(parent, ast.NamedExpr)


def _shared_mutable_names(
    module: ModuleContext, literals: Mapping[str, ast.expr]
) -> frozenset[str]:
    """Return mutable literal names read anywhere other than as a ``default=``.

    Any other read can alias, pass on or mutate the object, so its contents
    at the field declaration are unknown from source alone.
    """
    names = {
        name
        for name, value in literals.items()
        if isinstance(value, (ast.List, ast.Dict, ast.Set))
    }
    shared: set[str] = set()
    for node in ast.walk(module.source.tree):
        if not (
            isinstance(node, ast.Name)
            and node.id in names
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        parent = module.source.parents.get(node)
        if not (isinstance(parent, ast.keyword) and parent.arg == "default"):
            shared.add(node.id)
    return frozenset(shared)


def _empty_set_call(expression: ast.expr) -> bool:
    return (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Name)
        and expression.func.id == "set"
        and not expression.args
        and not expression.keywords
    )


def _empty(expression: ast.expr) -> bool:
    if isinstance(expression, ast.Dict):
        return not expression.keys
    assert isinstance(expression, (ast.List, ast.Set))
    return not expression.elts


def _builtin_type(name: str) -> bool:
    value = getattr(builtins, name, None)
    return isinstance(value, type)


def _dotted(node: ast.AST) -> list[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return []
