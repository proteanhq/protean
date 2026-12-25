"""Rewrite type-named field functions as annotations.

An annotation takes a ``field()``, ``auto()`` or ``timestamp()`` call where it needs one.
"""

from __future__ import annotations

import ast
import builtins
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import override

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.associations import Declaration, Links
from protean.upgrade_rewrite.class_form import ModuleContext, _exported
from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.field_names import (
    ELEMENT_FIELDS,
    FIELD_MODULES,
    IDENTITY_FIELDS,
    OTHER_FIELDS,
    POSITIONAL,
    SCALARS,
    SUPPORTED,
    FieldCall,
    bound_arguments,
    conditional_import,
    element_expression,
    resolve_field,
)
from protean.upgrade_rewrite.field_roles import (
    STORED,
    FieldSite,
    Role,
    held_type,
    identifier_default_reason,
    identifier_role,
    linked_identity,
    may_hold_identity,
    surrogate_role,
    time_role,
    unreadable_reference_settings,
    unset_identifier_reason,
    unsorted_identifier_default_reason,
)
from protean.upgrade_rewrite.field_types import (
    EnumInfo,
    EnumResolver,
    TypeNames,
    class_binds,
    shadows,
    single_top_level_bindings,
)
from protean.upgrade_rewrite.findings import OldForm, old_form
from protean.upgrade_rewrite.identity import identity_settings
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.scope import dotted
from protean.upgrade_rewrite.source import Edit

# Scalars whose new type an identifier accepts.
IDENTIFIER_SCALARS = {"String", "Text", "Integer"}
# Field functions that hold text. An ``Identifier`` with ``identifier=True`` takes its
# type from the domain's settings instead.
TEXT_FIELDS = {"String", "Text", "Identifier"}
# The module that defines each function the pass writes.
WRITTEN_FUNCTIONS = {
    "auto": "protean.fields.simple",
    "field": "protean.fields.spec",
    "timestamp": "protean.fields.spec",
}
ALLOWED_OPTIONS = {
    "choices",
    "default",
    "default_factory",
    "deprecated",
    "description",
    "error_messages",
    "frozen",
    "greater_than",
    "init",
    "less_than",
    "max_length",
    "max_value",
    "min_length",
    "min_value",
    "pattern",
    "pickled",
    "precision",
    "referenced_as",
    "renamed_from",
    "required",
    "sanitize",
    "scale",
    "transitions",
    "unique",
    "validators",
    "identifier",
    "auto_now",
    "auto_now_add",
}
CHECK_OPTIONS = {
    "choices",
    "frozen",
    "greater_than",
    "less_than",
    "max_length",
    "max_value",
    "min_length",
    "min_value",
    "pattern",
    "precision",
    "scale",
    "transitions",
    "unique",
}
LEAVE_OPTIONS = {"referenced_as"}
STRUCTURAL_OPTIONS = {"enum_cls", "content_type", "value_type"}
IDENTITY_OPTIONS = {"identity_function", "identity_strategy", "identity_type"}
# Options that choose a role when true and have no effect when false.
ROLE_FLAGS = {"auto_now", "auto_now_add", "identifier", "increment"}


@dataclass
class _Option:
    name: str
    value: ast.expr | None = None
    rendered: str | None = None

    def source(self, module: ModuleContext) -> str:
        if self.rendered is not None:
            return self.rendered
        assert self.value is not None
        return module.source.segment(self.value)


@dataclass
class _Result:
    changes: ImportChanges = field(default_factory=ImportChanges)
    text: str | None = None
    reason: str | None = None
    # The function the new statement calls, if it calls one.
    uses: str | None = None
    behaviours: list[tuple[str, str]] = field(default_factory=list)


class FieldFormPass:
    """Rewrite old field calls directly declared in class bodies."""

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return statement edits, findings and import changes for one module."""
        project = module.project
        if project.links is None:
            project.links = Links(project, _local_reason)
        return _Rewriter(module, project.links).run()


def _local_reason(links: Links, module: ModuleContext, site: FieldCall) -> str | None:
    """Return why the pass cannot write ``site``, apart from what its child declares."""
    return _Rewriter(module, links).statement(site).reason


class _Rewriter:
    def __init__(self, module: ModuleContext, links: Links) -> None:
        self.module = module
        self.links = links
        self.source = module.source
        self.changes = ImportChanges()
        self.edits: list[Edit] = []
        self.forms: list[OldForm] = []
        self.elements = links.classes.elements(module)
        self.needed: set[str] = set()
        self.bindings = {name: self._binding(name) for name in WRITTEN_FUNCTIONS}
        self.names = {
            name: binding[0] if binding else name
            for name, binding in self.bindings.items()
        }

    def run(self) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        deleted = self.links.plain_deletions(self.module)
        for site in self.links.calls(self.module):
            declaration = self.links.deleted(site.statement)
            if declaration is not None:
                deleted.append(declaration)
            else:
                self._rewrite_site(site)
        self._delete_declarations(deleted)
        for name in sorted(self.needed):
            self.changes.require("protean.fields", name)
        if self.module.rewritten_fields:
            self._remove_imports()
        self.forms.sort(
            key=lambda form: (_line(form), form.behaviour, form.finding.code)
        )
        return self.edits, self.forms, self.changes

    def _rewrite_site(self, site: FieldCall) -> None:
        """Rewrite one call, or list it as left unchanged."""
        result = self.statement(site)
        left = self.links.left(site.statement) or result.reason
        if left or result.text is None:
            reason = left or "Left unchanged: rewrite this field by hand."
            self._form(site.statement, codes.OLD_FIELD_FUNCTION, reason, left=True)
            return
        if result.uses is not None and self._needs_import(result.uses):
            self.needed.add(result.uses)
        self._replaces(site.statement)
        self.edits.append(
            Edit(
                self.source.start(site.statement),
                self.source.end(site.statement),
                result.text,
            )
        )
        self.changes.extend(result.changes)
        self._form(site.statement, codes.OLD_FIELD_FUNCTION, result.text)
        for code, fix in result.behaviours:
            self._form(site.statement, code, fix, behaviour=True)

    def statement(self, site: FieldCall) -> _Result:
        """Return the new statement of ``site``, or the reason its own module gives to leave it."""
        if site.several:
            return _Result(reason=_several_calls_reason())
        if site.cls is None or site.target is None:
            return _Result(reason=_shared_type_reason(site.kind))
        if conditional_import(self.module, site.call.func):
            return _Result(reason=_conditional_import_reason())
        form = {
            "HasMany": _AssociationStatement,
            "HasOne": _AssociationStatement,
            "Reference": _ReferenceStatement,
            "ValueObject": _ValueObjectStatement,
        }.get(site.kind, _Statement)
        result = form(self.module, site, self.links, self.names).run()
        if result.uses is not None and self._clashes(result.uses, site.cls):
            return _Result(reason=_function_clash_reason(result.uses, self.names))
        return result

    def _clashes(self, function: str, cls: ast.ClassDef) -> bool:
        """Return whether another binding takes the name of ``function`` in ``cls``."""
        binding = self.bindings[function]
        return binding is None or shadows(self.module, cls, binding[0])

    def _needs_import(self, function: str) -> bool:
        binding = self.bindings[function]
        return binding is not None and binding[1]

    def _replaces(self, statement: ast.stmt) -> None:
        """Record that the pass writes over ``statement``."""
        self.module.rewritten_fields.append(
            (self.source.start(statement), self.source.end(statement))
        )

    # --- the link declarations of a child ----------------------------------

    def _delete_declarations(self, deleted: list[Declaration]) -> None:
        """Delete each declaration that a parent's new field replaces."""
        by_class: dict[ast.ClassDef, list[ast.stmt]] = {}
        for declaration in deleted:
            statement = declaration.statement
            by_class.setdefault(declaration.child.cls, []).append(statement)
            self._replaces(statement)
            field_name = declaration.association.label
            self._form(
                statement,
                codes.OLD_FIELD_FUNCTION,
                f"Delete this line. `{field_name}` now adds the link and the parent object to `{declaration.child.name}`.",
            )
        for cls, statements in by_class.items():
            self.edits.extend(self._deletions(cls, statements))

    def _deletions(self, cls: ast.ClassDef, statements: list[ast.stmt]) -> list[Edit]:
        """Return the edits that delete ``statements`` and leave ``cls`` a body."""
        statements = sorted(statements, key=lambda each: each.lineno)
        edits = []
        if len(statements) == len(cls.body):
            first = statements.pop(0)
            end = self.source.end(first)
            if self.source.fills_lines(first):
                line_end = self.source.statement_lines(first)[1]
                end = self.source.start(first) + len(
                    self.source.text[self.source.start(first) : line_end].rstrip()
                )
            edits.append(Edit(self.source.start(first), end, "pass"))
        runs: list[tuple[int, int]] = []
        for statement in statements:
            if not self.source.fills_lines(statement):
                span = self.source.start(statement), self.source.end(statement)
                edits.append(Edit(*span, "pass"))
                continue
            first_line, last_line = statement.lineno, _end_line(statement)
            if runs and self._blank_between(runs[-1][1], first_line):
                first_line = runs.pop()[0]
            runs.append((first_line, last_line))
        edits.extend(self._delete_run(cls, *run) for run in runs)
        return edits

    def _delete_run(self, cls: ast.ClassDef, first: int, last: int) -> Edit:
        """Return the edit that deletes a run of lines, with the blank lines it leaves at the top of the body."""
        if first == cls.body[0].lineno and last < _end_line(cls):
            while not self.source.line(last + 1).strip():
                last += 1
        return self.source.delete_lines(first, last)

    def _blank_between(self, last: int, first: int) -> bool:
        return not any(self.source.line(n).strip() for n in range(last + 1, first))

    def _binding(self, function: str) -> tuple[str, bool] | None:
        """Return the usable spelling of ``function`` and whether it needs an import."""
        scope = self.module.scope
        protean_imports = {
            ("protean.fields", 0, function),
            (WRITTEN_FUNCTIONS[function], 0, function),
        }
        imported = next(
            (
                local
                for local, binding in scope.imported.items()
                if binding in protean_imports
                and local not in scope.module_names
                and local not in scope.conditional_imports
            ),
            None,
        )
        if imported is not None:
            return imported, False
        if (
            function in scope.imported
            or function in scope.module_names
            or function in scope.modules
        ):
            return None
        if function == "auto" and any(
            module == "enum" and not level for module, level, _ in scope.star_imports
        ):
            return None
        if any(
            module == "protean.fields" and not level and not conditional
            for module, level, conditional in scope.star_imports
        ):
            return function, False
        return function, True

    def _remove_imports(self) -> None:
        spans = self.module.rewritten_fields
        remaining = {
            node.id
            for node in ast.walk(self.source.tree)
            if isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and not any(start <= self.source.start(node) < end for start, end in spans)
        }
        remaining.update(_replacement_names(self.edits))
        remaining.update(_exported(self.source.tree))
        aliases: dict[tuple[str, str], set[str]] = {}
        for statement in self.source.tree.body:
            if (
                not isinstance(statement, ast.ImportFrom)
                or statement.module not in FIELD_MODULES
            ):
                continue
            for alias in statement.names:
                if alias.name in SUPPORTED:
                    key = (statement.module, alias.name)
                    aliases.setdefault(key, set()).add(alias.asname or alias.name)
        for (module, name), local_names in aliases.items():
            if local_names.isdisjoint(remaining):
                self.changes.discard(module, name)

    def _form(
        self,
        statement: ast.stmt,
        code: str,
        remediation: str,
        *,
        left: bool = False,
        behaviour: bool = False,
    ) -> None:
        """List ``statement`` under ``code``."""
        self.forms.append(
            old_form(
                code,
                self.source.path,
                statement.lineno,
                detail=self.source.segment(statement),
                remediation=remediation,
                left=left,
                behaviour=behaviour,
            )
        )


class _Statement:
    def __init__(
        self,
        module: ModuleContext,
        site: FieldCall,
        links: Links,
        names: dict[str, str],
    ) -> None:
        self.module = module
        self.site = site
        self.links = links
        self.elements = links.classes.elements(module)
        # The name of the new field.
        self.name = site.target or ""
        # The local name of each function the pass writes.
        self.names = names
        self.source = module.source
        self.result = _Result()
        assert site.cls is not None
        self.types = TypeNames(module, site.cls, self.result.changes)
        self.enums = EnumResolver(module)
        self.defaults = DefaultSorter(module)
        self.options: list[_Option] = []
        self.by_name: dict[str, ast.expr] = {}
        self.enum: EnumInfo | None = None
        self.item_type: str | None = None
        # The arguments that follow the options of the source.
        self.trailing: list[str] = []
        self.required = False
        self.has_default = False
        self.default_text: str | None = None
        self.default_factory = False
        self.annotation = ""
        self.flags: set[str] = set()
        self.role: Role | None = None
        self.identity_findings: list[tuple[str, str]] = []

    @property
    def identifier(self) -> bool:
        return "identifier" in self.flags

    def run(self) -> _Result:
        for step in (
            self._arguments,
            self._decimal_digits,
            self._set_role,
            self._early_guard,
            self._set_enum,
            self._set_annotation,
            self._set_default,
        ):
            reason = step()
            if reason:
                return self._leave(reason)
        return self._render()

    def _arguments(self) -> str | None:
        options, reason = self._bind_arguments()
        if reason:
            return reason
        self.options = options
        self.by_name = {
            option.name: option.value for option in options if option.value is not None
        }
        if len(self.by_name) != len(options):
            return "Left unchanged: the call repeats an argument. Write the new field statement by hand."
        present = {option.name for option in options}
        factory = self.by_name.get("default_factory")
        if (
            "default" in present
            and factory is not None
            and not (isinstance(factory, ast.Constant) and factory.value is None)
        ):
            return "Left unchanged: the call declares both `default=` and `default_factory=`. Keep one, then write the new field statement by hand."
        reason = self._refused_option(present)
        if reason:
            return reason
        required = self.by_name.get("required")
        if required is not None and (
            not isinstance(required, ast.Constant)
            or not any(required.value is value for value in (True, False, None))
        ):
            return "Left unchanged: the pass cannot settle `required`. Write the annotation and its default by hand."
        self.required = bool(required and required.value is True)
        return self._settle_flags()

    def _decimal_digits(self) -> str | None:
        """Return why a ``Decimal`` with only one of its digit counts must stay."""
        if self.site.kind != "Decimal":
            return None
        counts = {name: self.by_name.get(name) for name in ("precision", "scale")}
        missing = [
            name
            for name, value in counts.items()
            if value is None or self.defaults.is_none(value)
        ]
        if len(missing) != 1:
            return None
        return f"Left unchanged: a `Decimal` declares `precision` and `scale` together, and this call has no `{missing[0]}`. Add `{missing[0]}=` to the call, then run the command again."

    def _refused_option(self, present: set[str]) -> str | None:
        """Return why an argument that the new form does not take stops the rewrite."""
        forbidden = present & LEAVE_OPTIONS
        if forbidden:
            name = min(forbidden)
            return f"Left unchanged: `{name}` needs its own rewrite. Write the new field statement by hand."
        unknown = present - ALLOWED_OPTIONS - STRUCTURAL_OPTIONS
        if self.site.kind == "Auto":
            unknown -= IDENTITY_OPTIONS | {"increment"}
        if unknown:
            name = min(unknown)
            return f"Left unchanged: `field()` does not declare `{name}`. Write the new field statement by hand."
        return None

    def _settle_flags(self) -> str | None:
        """Read each role option as true or false, and take it out of the arguments."""
        for name in sorted(ROLE_FLAGS & set(self.by_name)):
            value = self.by_name.pop(name)
            if not isinstance(value, ast.Constant) or not (
                value.value is None or isinstance(value.value, bool)
            ):
                return f"Left unchanged: the pass cannot settle `{name}`. Write `{name}=True` or remove the argument, then run the command again."
            if value.value:
                self.flags.add(name)
        self.options = [
            option for option in self.options if option.name not in ROLE_FLAGS
        ]
        return None

    def _set_role(self) -> str | None:
        """Choose the new form of an identifier, a surrogate key or a time field."""
        if "increment" in self.flags:
            form = (
                "field(identifier=True, default_factory=...)"
                if self.identifier
                else "field(default_factory=..., unique=True)"
            )
            return f"Left unchanged: the new form has no `increment`, because no database assigns a field's value. Write `{form}` by hand, with a function that returns the next number."
        if self.site.kind in IDENTITY_FIELDS:
            return self._set_identity_role()
        if self.identifier and self.site.kind in SCALARS - IDENTIFIER_SCALARS:
            return f"Left unchanged: an identifier is `str`, `int` or `uuid.UUID`, and `{self.site.kind}` holds another type. Choose one of these types, then write `field(identifier=True)` on it by hand."
        times = self.flags & {"auto_now", "auto_now_add"}
        if times:
            return self._set_time_role(times)
        if self.identifier and self.site.kind not in SCALARS:
            return f"Left unchanged: `{self.site.kind}` cannot be an identifier. Remove `identifier=True`, then write the new field statement by hand."
        return None

    def _set_identity_role(self) -> str | None:
        if self.flags & {"auto_now", "auto_now_add"}:
            return _not_a_time_reason(self.site.kind)
        site = self._field_site()
        settings = identity_settings(self.module.project, self.source.path)
        if self.identifier:
            return self._take(identifier_role(site, settings))
        if self.site.kind == "Auto":
            return self._take(surrogate_role(site, settings))
        if settings is None:
            return unreadable_reference_settings(site)
        self.identity_findings = may_hold_identity(settings)
        return None

    def _set_time_role(self, times: set[str]) -> str | None:
        if self.site.kind not in {"Date", "DateTime"}:
            return _not_a_time_reason(self.site.kind)
        if len(times) > 1:
            return "Left unchanged: the call sets both `auto_now` and `auto_now_add`. Keep one, then run the command again."
        on = "save" if "auto_now" in times else "create"
        return self._take(time_role(self._field_site(), on))

    def _field_site(self) -> FieldSite:
        assert self.site.cls is not None and self.site.target is not None
        return FieldSite(
            self.site.target, self.site.cls, self.by_name, self.elements, self.defaults
        )

    def _take(self, role: Role | str) -> str | None:
        """Keep a role, or return the reason that stands in its place."""
        if isinstance(role, str):
            return role
        self.role = role
        return None

    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        """Bind positional and keyword arguments to their old parameter names."""
        names = POSITIONAL.get(self.site.kind, ())
        if len(self.site.call.args) > len(names):
            return (
                [],
                "Left unchanged: the call passes too many positional arguments. Write the new field statement by hand.",
            )
        options = []
        for name, value in zip(names, self.site.call.args, strict=False):
            if isinstance(value, ast.Starred):
                return (
                    [],
                    "Left unchanged: the call unpacks arguments with `*`. Write the new field statement by hand.",
                )
            options.append(_Option(name, value))
        for keyword in self.site.call.keywords:
            if keyword.arg is None:
                return (
                    [],
                    "Left unchanged: the call unpacks arguments with `**`. Write the new field statement by hand.",
                )
            options.append(_Option(keyword.arg, keyword.value))
        return options, None

    def _early_guard(self) -> str | None:
        maximum = self.by_name.get("max_length")
        unbounded = maximum is None or (
            isinstance(maximum, ast.Constant) and maximum.value is None
        )
        if not unbounded:
            return None
        if self.role is not None:
            return self._unbounded_generated_text()
        return self._unbounded_text() if self.site.kind in TEXT_FIELDS else None

    def _unbounded_generated_text(self) -> str | None:
        """Return why generated text with no length must stay, if a stored key needs one."""
        assert self.role is not None and self.site.cls is not None
        if self.role.identity_type != "string":
            return None
        if not self.identifier:
            if self._unique_or_indexed():
                return "Left unchanged: add `auto(max_length=..., unique=True)` and choose the length."
            return None
        if self.elements.kind(self.site.cls) in STORED and isinstance(
            self.by_name.get("choices"), (ast.List, ast.Tuple)
        ):
            return "Left unchanged: a stored identifier with `choices` needs a length. Add `max_length=` to the call, then run the command again."
        return None

    def _unique_or_indexed(self) -> bool:
        """Return whether the field is unique, or an index names it or may name it."""
        unique = self.by_name.get("unique")
        return (
            isinstance(unique, ast.Constant) and unique.value is True
        ) or self._indexed(self.name) is not False

    def _unbounded_text(self) -> str | None:
        """Return why a text field with no length must stay, if a stored key needs one."""
        assert self.site.cls is not None
        if self.identifier:
            element = self.elements.kind(self.site.cls)
            required = element is None or element in STORED
            fix = "Left unchanged: add `field(identifier=True, max_length=...)` and choose the length."
        else:
            required = False
            fix = "Left unchanged: add `field(max_length=..., unique=True)` and choose the length."
        if not required and not self._unique_or_indexed():
            return None
        if self.site.kind == "String":
            fix += " The stored column holds 255 characters on the old form."
        return fix

    def _indexed(self, name: str, *, keys_only: bool = True) -> bool | None:
        """Return whether an index names ``name``, or ``None`` when one may.

        The indexes of the class and of each project class that extends it count.
        With ``keys_only=False``, so do the ``include`` and ``where`` of an index.
        """
        assert self.site.cls is not None
        holder = ClassRef(self.module, self.site.cls)
        mentions = [
            _index_mentions(module, trusted, value, name, frozenset(), keys_only)
            for each in [holder, *self.links.classes.descendants(holder)]
            for module, trusted, value in self._index_values(each)
        ]
        return _any_mention(mentions)

    def _index_values(
        self, ref: ClassRef
    ) -> Iterable[tuple[ModuleContext, set[str], ast.expr]]:
        """Yield each ``indexes`` value of a class, with its module and the names bound once there."""
        classes = self.links.classes
        values = [(ref.module, k) for k in ref.cls.keywords]
        for form in classes.elements(ref.module).declarations(ref.cls):
            source = form.source or ref.module.source
            values.extend((classes.module(source), option) for option in form.options)
        found = [(module, k.value) for module, k in values if k.arg == "indexes"]
        found.extend((ref.module, value) for value in _meta_indexes(ref.cls))
        for module, value in found:
            yield module, single_top_level_bindings(module.source), value

    def _set_enum(self) -> str | None:
        expression = self.by_name.get("enum_cls")
        if expression is None and "choices" in self.by_name:
            choices = self.by_name["choices"]
            if not isinstance(choices, (ast.List, ast.Tuple)):
                expression = choices
        if expression is None:
            return None
        assert self.site.cls is not None
        root = dotted(expression)
        if not (root and class_binds(self.site.cls, root[0])):
            self.enum = self.enums.resolve(expression)
        if self.enum is None:
            return "Left unchanged: the pass cannot resolve this Enum and its members. Import it from a readable project module, then write the Enum annotation and default by hand."
        return None

    def _set_annotation(self) -> str | None:
        identity_type = self.role.identity_type if self.role is not None else None
        if self.enum is not None and (self.identifier or identity_type is not None):
            return "Left unchanged: an identifier or a generated value takes no Enum `choices`. Write `choices=` as a list of values or remove it, then run the command again."
        if identity_type is not None:
            self.annotation = self.types.identity(identity_type)
            return None
        if self.enum is not None:
            self.annotation = self.enum.annotation
            return None
        if self.site.kind == "List":
            annotation, item, reason = self._list_annotation()
            self.annotation, self.item_type = annotation or "", item
            return reason
        if self.site.kind == "Dict":
            return self._set_dict_annotation()
        self.annotation = self.types.scalar(self.site.kind)
        return None

    def _set_dict_annotation(self) -> str | None:
        value = self.by_name.get("value_type")
        if value is None:
            any_type = self.types.any()
            self.annotation = f"dict[str, {any_type}] | list[{any_type}]"
            return None
        if self._field_kind(value) != "ValueObject":
            return "Left unchanged: the new form of a `Dict` takes a value object as its value type. Write `dict[str, Any]`, or a shared value-object type, by hand."
        item, reason = self._value_object_item(value)
        self.annotation, self.item_type = f"dict[str, {item}]", item
        return reason

    def _field_kind(self, expression: ast.expr) -> str | None:
        """Return the Protean field that an item type names or calls."""
        called = isinstance(expression, ast.Call)
        return resolve_field(self.module, expression.func if called else expression)  # type: ignore[attr-defined]

    def _value_object_item(self, item: ast.expr) -> tuple[str | None, str | None]:
        """Return the value object that a ``ValueObject`` item names, or the reason to leave it."""
        if not isinstance(item, ast.Call):
            return None, _unmapped_item_reason()
        arguments = bound_arguments("ValueObject", item)
        if arguments is None or set(arguments) != {"value_object_cls"}:
            return None, _item_options_reason()
        if "choices" in self.by_name:
            return (
                None,
                "Left unchanged: a value object takes no `choices`. Check the value in an invariant of the value object, then remove `choices=`.",
            )
        return self._element_name("ValueObject", item)

    def _element_name(self, kind: str, call: ast.Call) -> tuple[str | None, str | None]:
        """Return the class that ``call`` names as an annotation writes it, or the reason to leave it."""
        found = self.links.element(self.module, kind, call, self.site.statement)
        if isinstance(found, str):
            return None, found
        expression = element_expression(kind, call)
        assert expression is not None
        if isinstance(expression, ast.Constant):
            return f'"{expression.value!s}"', None
        return self.source.segment(expression), None

    def _list_annotation(self) -> tuple[str | None, str | None, str | None]:
        content = self.by_name.get("content_type")
        if content is None:
            item = self.types.any()
            return f"list[{item}]", None, None
        if isinstance(content, ast.Name) and content.id == "list":
            return (
                None,
                None,
                "Left unchanged: a collection inside a collection is not a field. Write the item as a shared value-object type.",
            )
        kind = self._field_kind(content)
        if kind is not None:
            return self._protean_item(content, kind)
        return self._python_item(content)

    def _protean_item(
        self, content: ast.expr, kind: str
    ) -> tuple[str | None, str | None, str | None]:
        """Return the annotation of a Protean field used as a list item."""
        if kind == "ValueObject":
            item, reason = self._value_object_item(content)
            return f"list[{item}]", item, reason
        if kind in OTHER_FIELDS | IDENTITY_FIELDS | ELEMENT_FIELDS or kind == "List":
            return (
                None,
                None,
                "Left unchanged: an annotation has no form for a list of this field. Write a shared item type by hand.",
            )
        if kind == "Status":
            return (
                None,
                None,
                "Left unchanged: an Enum item type needs a shared field type.",
            )
        if isinstance(content, ast.Call) and (content.args or content.keywords):
            return None, None, _item_options_reason()
        if kind == "Dict":
            any_type = self.types.any()
            item = f"dict[str, {any_type}]"
            return f"list[{item}]", item, None
        if kind in SCALARS:
            item = self.types.scalar(kind)
            return f"list[{item}]", item, None
        return self._unmapped_item()

    def _python_item(
        self, content: ast.expr
    ) -> tuple[str | None, str | None, str | None]:
        """Return the annotation of a builtin Python list item."""
        if isinstance(content, ast.Name) and content.id in {
            "str",
            "int",
            "float",
            "bool",
        }:
            return f"list[{content.id}]", content.id, None
        if isinstance(content, ast.Name) and content.id == "dict":
            any_type = self.types.any()
            item = f"dict[str, {any_type}]"
            return f"list[{item}]", item, None
        return self._unmapped_item()

    @staticmethod
    def _unmapped_item() -> tuple[None, None, str]:
        return (
            None,
            None,
            _unmapped_item_reason(),
        )

    def _set_default(self) -> str | None:
        if self.role is not None:
            self.default_text = self.role.factory
            self.has_default = self.default_factory = self.role.factory is not None
            return self._unset_identifier()
        reason = self._read_default()
        if reason:
            return reason
        if self.identifier:
            constant = self.has_default and not self.default_factory
            return identifier_default_reason() if constant else self._unset_identifier()
        if self.required and self._empty_text_default():
            return 'Left unchanged: the old field is required and refuses its own default `""`. Remove `default=` to keep the field required, or remove `required=True` to allow an empty value.'
        if self._optional(self.by_name.get("default")) and (
            self.has_default or self.site.kind not in {"List", "Dict"}
        ):
            self.annotation = _or_none(self.annotation)
        return None

    def _unset_identifier(self) -> str | None:
        """Return why an ``init=False`` identifier must stay, if nothing would fill it."""
        generated = self.role is not None and self.role.function == "auto"
        init = self.by_name.get("init")
        if (
            self.identifier
            and not generated
            and not self.has_default
            and isinstance(init, ast.Constant)
            and init.value is False
        ):
            return unset_identifier_reason()
        return None

    def _read_default(self) -> str | None:
        """Set the default of the new field, or return the reason to leave the call."""
        default = self.by_name.get("default")
        factory = self.by_name.get("default_factory")
        if isinstance(factory, ast.Constant) and factory.value is None:
            factory = None
        self.has_default = default is not None or factory is not None
        if default is not None:
            sorted_default = self.defaults.sort(default, self.enum)
            if sorted_default is None:
                if self.identifier:
                    return unsorted_identifier_default_reason()
                return "Left unchanged: the pass cannot sort this default. Choose `default=` for a value or `default_factory=` for a function."
            self.default_text, self.default_factory = sorted_default
        elif factory is not None:
            self.default_text = self.source.segment(factory)
            self.default_factory = True
        elif not self.identifier:
            self._implicit_default()
        return None

    def _implicit_default(self) -> None:
        """Give an optional field the empty default its old function creates."""
        if self.required:
            return
        if self.site.kind in {"List", "Dict", "HasMany"}:
            self.default_text = "dict" if self.site.kind == "Dict" else "list"
            self.default_factory = True
        else:
            self.default_text = "None"

    def _optional(self, default: ast.expr | None) -> bool:
        """Return whether the old field accepts ``None``."""
        return (not self.required and not self.has_default) or (
            default is not None and self.defaults.is_none(default)
        )

    def _render(self) -> _Result:
        options, error_keys, reason = self._field_options()
        if reason:
            return self._leave(reason)
        reason = self._validate_error_keys(
            error_keys, self._declared_error_checks(options)
        )
        if reason:
            return self._leave(reason)
        function = self.role.function if self.role is not None else "field"
        arguments = [
            *self._leading_arguments(),
            *(f"{option.name}={option.source(self.module)}" for option in options),
            *self.trailing,
        ]
        assignment = ""
        if arguments or self.default_factory or self.role is not None:
            if self.default_text is not None:
                name = "default_factory" if self.default_factory else "default"
                arguments.append(f"{name}={self.default_text}")
            assignment = f" = {self.names[function]}({', '.join(arguments)})"
            self.result.uses = function
        elif self.default_text is not None:
            assignment = f" = {self.default_text}"
        text = f"{self.name}: {self.annotation}{assignment}"
        shadowed = self._shadowed_builtin(text)
        if shadowed is not None:
            return self._leave(
                f"Left unchanged: this class, a function around it or the module rebinds `{shadowed}`, which the new field statement needs as the builtin. Rename that binding, then write this field statement by hand."
            )
        self.result.text = text
        self.result.behaviours = self._behaviours()
        return self.result

    def _leading_arguments(self) -> Iterable[str]:
        """Yield the arguments that state the field's role."""
        leading = self.role.leading if self.role is not None else None
        if leading is not None:
            yield leading
        if self.identifier and leading != "identifier=True":
            yield "identifier=True"

    def _shadowed_builtin(self, text: str) -> str | None:
        """Return a builtin name that ``text`` loads and the class, a function around it or the module rebinds."""
        scope = self.module.scope
        assert self.site.cls is not None
        shadowed = {
            node.id
            for node in ast.walk(ast.parse(text))
            if isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and hasattr(builtins, node.id)
            and (
                node.id in scope.imported
                or node.id in scope.modules
                or node.id in scope.module_names
                or shadows(self.module, self.site.cls, node.id)
            )
        }
        return min(shadowed) if shadowed else None

    def _field_options(self) -> tuple[list[_Option], list[str], str | None]:
        options = []
        error_keys: list[str] = []
        for option in self.options:
            mapped, keys, reason = self._field_option(option)
            if reason:
                return [], [], reason
            error_keys.extend(keys)
            if mapped is not None:
                options.append(mapped)
        if self._adds_empty_floor() and not any(
            option.name == "min_length" for option in options
        ):
            options.append(_Option("min_length", rendered="0"))
        elif self._keeps_required_floor():
            options.append(_Option("min_length", rendered="1"))
        return options, error_keys, None

    def _field_option(
        self, option: _Option
    ) -> tuple[_Option | None, list[str], str | None]:
        """Map one old argument to its ``field()`` argument."""
        name = option.name
        if name in {
            "required",
            "default",
            "default_factory",
            "pickled",
            "enum_cls",
            "content_type",
            "value_type",
            "to_cls",
            "value_object_cls",
            *IDENTITY_OPTIONS,
        }:
            return None, [], None
        if self.enum is not None and name in {
            "choices",
            "max_length",
            "min_length",
            "sanitize",
        }:
            return None, [], None
        value = option.value
        if name == "choices" and isinstance(value, ast.Tuple):
            rendered = (
                "["
                + ", ".join(self.source.segment(element) for element in value.elts)
                + "]"
            )
            return _Option(name, rendered=rendered), [], None
        if name == "error_messages":
            assert value is not None
            messages, keys, reason = _error_messages(self.module, value)
            if reason:
                return None, [], reason
            return _Option(name, rendered=messages), keys, None
        return _Option(name, value), [], None

    def _adds_empty_floor(self) -> bool:
        return not self.required and self._empty_text_default()

    def _empty_text_default(self) -> bool:
        """Return whether a string with no ``min_length`` defaults to ``""``."""
        if (
            self.enum is not None
            or self.role is not None
            or self.site.kind not in TEXT_FIELDS
            or "min_length" in self.by_name
        ):
            return False
        if self.default_factory:
            return self.default_text == "str"
        default = self.by_name.get("default")
        return default is not None and self.defaults.is_empty_text(default)

    def _keeps_required_floor(self) -> bool:
        """Return whether a required string needs ``min_length=1`` to keep refusing ``""``.

        The old required string refuses ``""`` even with a default. A plain
        ``str`` annotation keeps that floor, and ``str | None`` drops it.
        """
        return (
            self.required
            and self.enum is None
            and self.site.kind in TEXT_FIELDS
            and "min_length" not in self.by_name
            and self.annotation.endswith(" | None")
        )

    def _declared_error_checks(self, options: list[_Option]) -> set[str]:
        """Return the checks that the rewritten arguments actually enable."""
        declared = {"unique"} if self.identifier else set()
        declared.update(
            option.name
            for option in options
            if option.name in CHECK_OPTIONS and self._enables_check(option)
        )
        return declared

    def _enables_check(self, option: _Option) -> bool:
        value = self.by_name.get(option.name)
        if value is None:
            return option.rendered is not None
        if option.name in {"unique", "frozen"}:
            return isinstance(value, ast.Constant) and value.value is True
        return not (isinstance(value, ast.Constant) and value.value is None)

    def _validate_error_keys(self, keys: list[str], declared: set[str]) -> str | None:
        for key in keys:
            if key == "required":
                if not self._required_message_allowed():
                    return "Left unchanged: the rewritten field does not declare the `required` error message. Remove that key, or add the argument that keeps the empty-value check."
            elif key != "type" and key not in declared:
                return f"Left unchanged: the rewritten field does not declare the `{key}` error message. Remove that key or add the matching `field()` argument."
        return None

    def _required_message_allowed(self) -> bool:
        if self.role is not None:
            return self.role.takes_required_message
        if self.identifier:
            return not self.has_default
        if self.required and not self.has_default:
            return True
        if self.site.kind == "List" and self.item_type == "str":
            return True
        if not self.has_default:
            return False
        if self.annotation == "str" and self.default_text not in {"None", '""', "''"}:
            minimum = self.by_name.get("min_length")
            if self._adds_empty_floor():
                return False
            return not (isinstance(minimum, ast.Constant) and minimum.value == 0)
        return False

    def _behaviours(self) -> list[tuple[str, str]]:
        if self.role is not None:
            return self.role.behaviours
        if self.identifier:
            return []
        return [*self.identity_findings, *self._value_behaviours()]

    def _value_behaviours(self) -> list[tuple[str, str]]:
        """Return the changes in the values that a field with no role holds."""
        found = []
        if (
            self.site.kind == "String"
            and "max_length" not in self.by_name
            and self.enum is None
        ):
            found.append(
                (
                    codes.FIELD_LENGTH_LIMIT_DROPPED,
                    "Add `field(max_length=...)` to keep a length limit. The stored column keeps 255 characters until a migration widens it.",
                )
            )
        empty = self._empty_values()
        if empty:
            values = " and ".join(empty)
            found.append(
                (
                    codes.FIELD_REFUSES_EMPTY,
                    f"The new form refuses {values}. Add `field(min_length=0)` for an empty field value, or a shared field type with `min_length=0` for an empty item.",
                )
            )
        if self.enum is not None:
            dropped = [
                name
                for name in ("max_length", "min_length", "sanitize")
                if name in self.by_name
            ]
            suffix = (
                f" The rewrite drops {', '.join(f'`{name}`' for name in dropped)}."
                if dropped
                else ""
            )
            found.append(
                (
                    codes.FIELD_HOLDS_ENUM_MEMBER,
                    f"The field now holds an Enum member instead of its value.{suffix}",
                )
            )
        return found

    def _empty_values(self) -> list[str]:
        values = []
        if self.required and not self.has_default and self.site.kind == "List":
            values.append("`[]`")
        elif self.required and not self.has_default and self.site.kind == "Dict":
            # A dict of value objects takes no list in the old form either.
            values.extend(("`{}`",) if self.item_type else ("`{}`", "`[]`"))
        if self.site.kind == "List" and self.item_type == "str":
            values.append('an item `""`')
        if (
            self.site.kind in TEXT_FIELDS
            and self.enum is None
            and not self.required
            and self.has_default
            and "min_length" not in self.by_name
            and not self._adds_empty_floor()
            and self.default_text not in {"None", '""', "''"}
        ):
            values.append('`""`')
        return values

    def _leave(self, reason: str) -> _Result:
        self.result.reason = reason
        self.result.text = None
        self.result.changes = ImportChanges()
        return self.result


# Options that the pass reads on a ``ValueObject`` call. A true ``identifier`` leaves the
# call unchanged.
_EMBEDDED_OPTIONS = {
    "default",
    "deprecated",
    "description",
    "error_messages",
    "identifier",
    "renamed_from",
    "required",
    "unique",
    "validators",
}
# Options that a field holding child entities takes.
_CHILD_OPTIONS = {
    "deprecated",
    "description",
    "error_messages",
    "frozen",
    "init",
    "renamed_from",
    "validators",
}


class _ElementStatement(_Statement):
    """The new statement of a field that names an element class."""

    options_taken: set[str] = _EMBEDDED_OPTIONS

    @override
    def _refused_option(self, present: set[str]) -> str | None:
        refused = present - self.options_taken - set(POSITIONAL[self.site.kind])
        if not refused:
            return None
        return f"Left unchanged: the new form of `{self.site.kind}` takes no `{min(refused)}`. Remove it, then run the command again."


class _ValueObjectStatement(_ElementStatement):
    """``address = ValueObject(Address)`` as ``address: Address | None = None``."""

    @override
    def _set_annotation(self) -> str | None:
        name, reason = self._element_name(self.site.kind, self.site.call)
        self.annotation = name or ""
        return reason


class _AssociationStatement(_ElementStatement):
    """``HasMany`` as a list of children, and ``HasOne`` as one optional child."""

    options_taken = _CHILD_OPTIONS

    @override
    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        options, reason = super()._bind_arguments()
        # The old form ignores ``required`` and ``referenced_as``. ``Links`` reads ``via``.
        ignored = {"required", "referenced_as", "via"}
        return [each for each in options if each.name not in ignored], reason

    @override
    def _refused_option(self, present: set[str]) -> str | None:
        if self.site.kind == "HasMany":
            present = present - {"min_length", "max_length"}
        return super()._refused_option(present)

    @override
    def _set_annotation(self) -> str | None:
        name, reason = self._element_name(self.site.kind, self.site.call)
        if reason:
            return reason
        self.annotation = f"list[{name}]" if self.site.kind == "HasMany" else name or ""
        association = self.links.association(self.site.statement)
        via = self.links.via(association) if association is not None else None
        if via is not None:
            self.trailing.append(f"via={json.dumps(via, ensure_ascii=False)}")
        return None

    @override
    def _optional(self, default: ast.expr | None) -> bool:
        return self.site.kind == "HasOne"

    @override
    def _validate_error_keys(self, keys: list[str], declared: set[str]) -> str | None:
        if "type" in keys:
            return "Left unchanged: a field that holds child entities takes no `invalid` error message. Remove that key, then run the command again."
        return super()._validate_error_keys(keys, declared)


class _ReferenceStatement(_ElementStatement):
    """A ``Reference`` to another aggregate as a plain field of its identifier type."""

    options_taken = _EMBEDDED_OPTIONS - {"renamed_from"}

    @override
    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        options, reason = super()._bind_arguments()
        # ``Links`` reads ``referenced_as`` for the name of the new field.
        return [each for each in options if each.name != "referenced_as"], reason

    @override
    def _set_annotation(self) -> str | None:
        link = self.links.link_field(self.module, self.site)
        if isinstance(link, str):
            return link
        self.name = link.name
        path = link.target.module.source.path
        settings = identity_settings(self.module.project, path)
        found = linked_identity(link.identifier, settings)
        if found is None:
            return f"Left unchanged: the source does not settle the identifier type of `{link.target.name}`. Write `{link.name}` by hand with that type: `str`, `int` or `uuid.UUID`."
        identity_type, held_text = found
        reason = self._name_reason() or self._length_reason(identity_type)
        if reason:
            return reason
        self.annotation = self.types.identity(identity_type)
        self.identity_findings = [
            (
                codes.REFERENCE_ATTRIBUTE_REMOVED,
                self._removed_fix(link.target, self.annotation),
            ),
            *(held_type(identity_type) if held_text else []),
        ]
        return None

    def _name_reason(self) -> str | None:
        """Return why the class cannot take the new field name."""
        assert self.site.cls is not None and self.site.target is not None
        holder = ClassRef(self.module, self.site.cls)
        other = self.links.same_link(holder, self.site, self.name)
        if other is not None:
            return f"Left unchanged: this `Reference` and `{other}` both become a field named `{self.name}`. Give one of them another `referenced_as`, and move its stored links to that column."
        if self.links.taken(holder, self.name):
            return f"Left unchanged: the new field takes the name `{self.name}`, and this class, or a class above or below it, already has it. Rename the other one, then run the command again."
        if self._indexed(self.site.target, keys_only=False) is not False:
            return f"Left unchanged: an index names `{self.site.target}` or the pass cannot read `indexes`. Name `{self.name}` in the index, then run the command again."
        return None

    def _length_reason(self, identity_type: str) -> str | None:
        """Return why a text link in a stored key needs a length."""
        if identity_type != "string" or not self._unique_or_indexed():
            return None
        return f"Left unchanged: a stored `str` that is unique or indexed needs a length. Write `{self.name}` by hand with `field(max_length=...)`, and choose the length."

    @override
    def _set_default(self) -> str | None:
        default = self.by_name.get("default")
        if default is not None and not self.defaults.is_none(default):
            return "Left unchanged: the old default is an aggregate, and the new field holds its identifier. Write the new field statement by hand."
        return super()._set_default()

    def _removed_fix(self, target: ClassRef, annotation: str) -> str:
        """Return the fix that names the new field and what the class no longer has."""
        old = self.site.target
        checked = (
            " Each validator now receives the identifier."
            if "validators" in self.by_name
            else ""
        )
        return f"Use `{self.name}`. The `{old}` attribute and the `{old}` constructor keyword are removed: pass the identifier, and load the `{target.name}` from its repository.{checked} A fact event of this class, and a value object made from it, now holds `{self.name}` too. To state which aggregate the field names, declare `type {target.name}Id = {annotation}` and annotate both fields with it."


def _replacement_names(edits: list[Edit]) -> set[str]:
    """Return the names loaded by statements that replace old field calls."""
    return {
        node.id
        for edit in edits
        for node in ast.walk(ast.parse(edit.text))
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }


def _error_messages(
    module: ModuleContext, expression: ast.expr
) -> tuple[str | None, list[str], str | None]:
    if not isinstance(expression, ast.Dict):
        return (
            None,
            [],
            "Left unchanged: `error_messages` must be a dictionary the pass can read.",
        )
    parts = []
    keys = []
    for key_node, value_node in zip(expression.keys, expression.values, strict=True):
        if not isinstance(key_node, ast.Constant) or not isinstance(
            key_node.value, str
        ):
            return (
                None,
                [],
                "Left unchanged: every `error_messages` key must be a string literal.",
            )
        old = key_node.value
        new = {"invalid": "type", "invalid_choice": "choices"}.get(old, old)
        keys.append(new)
        key = json.dumps(new)
        parts.append(f"{key}: {module.source.segment(value_node)}")
    return "{" + ", ".join(parts) + "}", keys, None


def _meta_indexes(cls: ast.ClassDef) -> list[ast.expr]:
    """Return index options declared on a legacy nested ``Meta`` class."""
    meta = next(
        (
            statement
            for statement in cls.body
            if isinstance(statement, ast.ClassDef) and statement.name == "Meta"
        ),
        None,
    )
    if meta is None:
        return []
    return [
        value for option in meta.body if (value := _indexes_value(option)) is not None
    ]


def _indexes_value(option: ast.stmt) -> ast.expr | None:
    """Return the value of an ``indexes`` assignment."""
    if not isinstance(option, (ast.Assign, ast.AnnAssign)):
        return None
    targets = option.targets if isinstance(option, ast.Assign) else [option.target]
    if option.value is None or not any(
        isinstance(target, ast.Name) and target.id == "indexes" for target in targets
    ):
        return None
    return option.value


def _index_mentions(
    module: ModuleContext,
    trusted: set[str],
    expression: ast.expr,
    field_name: str,
    seen: frozenset[str],
    keys_only: bool,
) -> bool | None:
    """Return whether an ``indexes`` value names ``field_name``, or ``None`` when it may."""
    if isinstance(expression, ast.Name):
        if expression.id in seen:
            return None
        value = _index_binding(module, trusted, expression.id)
        if value is None:
            return None
        return _index_mentions(
            module, trusted, value, field_name, seen | {expression.id}, keys_only
        )
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
        return _any_mention(
            _index_mentions(module, trusted, element, field_name, seen, keys_only)
            for element in expression.elts
        )
    if isinstance(expression, ast.Call) and _name(expression.func) == "Index":
        return _index_call_mentions(expression, field_name, keys_only)
    return None


def _any_mention(mentions: Iterable[bool | None]) -> bool | None:
    """Return ``True`` when one mention is certain, else ``None`` when one is possible."""
    found = set(mentions)
    if True in found:
        return True
    return None if None in found else False


def _index_call_mentions(
    call: ast.Call, field_name: str, keys_only: bool
) -> bool | None:
    """Return whether an ``Index(...)`` call names ``field_name``, or ``None`` when it may."""
    mentions = [_text_mentions(argument, field_name) for argument in call.args]
    if not keys_only:
        for keyword in call.keywords:
            if keyword.arg is None:
                mentions.append(None)
            elif keyword.arg == "include":
                mentions.append(_text_mentions(keyword.value, field_name))
            elif keyword.arg == "where":
                mentions.append(_predicate_mentions(keyword.value, field_name))
    return _any_mention(mentions)


def _text_mentions(expression: ast.expr, field_name: str) -> bool | None:
    """Return whether a string, or a list or tuple of strings, holds ``field_name``."""
    if isinstance(expression, ast.Constant):
        return expression.value == field_name
    if isinstance(expression, (ast.List, ast.Tuple)):
        return _any_mention(
            _text_mentions(each, field_name) for each in expression.elts
        )
    return None


def _predicate_mentions(expression: ast.expr, field_name: str) -> bool | None:
    """Return whether a ``Q`` predicate filters on ``field_name``, or ``None`` when it may."""
    if isinstance(expression, ast.Constant):
        return False
    if isinstance(expression, ast.UnaryOp):
        return _predicate_mentions(expression.operand, field_name)
    if isinstance(expression, ast.BinOp):
        sides = (expression.left, expression.right)
        return _any_mention(_predicate_mentions(side, field_name) for side in sides)
    if isinstance(expression, ast.Call) and _name(expression.func) == "Q":
        mentions = [_predicate_mentions(each, field_name) for each in expression.args]
        mentions.extend(
            None if each.arg is None else each.arg.split("__")[0] == field_name
            for each in expression.keywords
        )
        return _any_mention(mentions)
    return None


def _index_binding(
    module: ModuleContext, trusted: set[str], name: str
) -> ast.expr | None:
    """Return the value a module name holds when a class header reads it.

    Only a name bound once, by a top-level statement, has a value known from
    source. A list or set read anywhere other than as an ``indexes`` value can
    change in place before the class header reads it.
    """
    if name not in trusted:
        return None
    value = _module_assignment(module, name)
    if isinstance(value, (ast.List, ast.Set)) and _read_outside_indexes(module, name):
        return None
    return value


def _read_outside_indexes(module: ModuleContext, name: str) -> bool:
    for node in ast.walk(module.source.tree):
        if not (
            isinstance(node, ast.Name)
            and node.id == name
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        parent = module.source.parents.get(node)
        if isinstance(parent, ast.keyword) and parent.arg == "indexes":
            continue
        if (
            isinstance(parent, ast.Assign)
            and parent.value is node
            and all(
                isinstance(target, ast.Name) and target.id == "indexes"
                for target in parent.targets
            )
        ):
            continue
        return True
    return False


def _module_assignment(module: ModuleContext, name: str) -> ast.expr | None:
    for statement in reversed(module.source.tree.body):
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in statement.targets
        ):
            return statement.value
        if (
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and statement.target.id == name
        ):
            return statement.value
    return None


def _name(expression: ast.expr) -> str | None:
    parts = dotted(expression)
    return parts[-1] if parts else None


def _or_none(annotation: str) -> str:
    """Return ``annotation`` with ``None`` allowed. A quoted name takes it inside the quotes."""
    if annotation.startswith('"'):
        return f'{annotation[:-1]} | None"'
    return f"{annotation} | None"


def _end_line(statement: ast.stmt) -> int:
    return statement.end_lineno or statement.lineno


def _shared_type_reason(kind: str) -> str:
    if kind in ELEMENT_FIELDS:
        return f"Left unchanged: this `{kind}` call is outside a class field statement. Write the annotation on each class that declares the field."
    return "Left unchanged: a field call outside a class field statement becomes a shared field type. Declare that type, then reference it here."


def _unmapped_item_reason() -> str:
    return "Left unchanged: the pass cannot map this item type. Write a shared field type by hand."


def _item_options_reason() -> str:
    return "Left unchanged: an item type with options needs a shared field type. Declare the limits on that type."


def _function_clash_reason(function: str, names: dict[str, str]) -> str:
    return f"Left unchanged: this class, a function around it or the module already binds `{names[function]}` to another function. Rename that binding, import `protean.fields.{function}` under a free name, then write this field statement by hand."


def _not_a_time_reason(kind: str) -> str:
    return f"Left unchanged: `{kind}` holds no time, so `auto_now` and `auto_now_add` have no new form on it. Remove the option, then run the command again."


def _several_calls_reason() -> str:
    return "Left unchanged: this statement holds more than one field call. Write one annotation and one default by hand."


def _conditional_import_reason() -> str:
    return "Left unchanged: a conditional import binds this field function. Make the import unconditional, then write the new field statement by hand."


def _line(form: OldForm) -> int:
    element = form.finding.element or ""
    line = element.rpartition(":")[2]
    return int(line) if line.isdigit() else 0
