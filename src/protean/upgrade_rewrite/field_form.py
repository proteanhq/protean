"""Rewrite type-named field functions as annotations.

An annotation takes a ``field()``, ``auto()`` or ``timestamp()`` call where it needs one.
"""

from __future__ import annotations

import ast
import builtins
import json
from collections.abc import Iterable
from dataclasses import dataclass, field

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.class_form import ModuleContext, _exported
from protean.upgrade_rewrite.elements import Elements
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.field_roles import (
    STORED,
    FieldSite,
    Role,
    identifier_default_reason,
    identifier_role,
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
)
from protean.upgrade_rewrite.findings import OldForm, old_form
from protean.upgrade_rewrite.forms import collect
from protean.upgrade_rewrite.identity import identity_settings
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.scope import FUNCTIONS
from protean.upgrade_rewrite.source import Edit

SCALARS = {
    "String",
    "Text",
    "Integer",
    "Float",
    "Decimal",
    "Boolean",
    "Date",
    "DateTime",
}
IDENTITY_FIELDS = {"Auto", "Identifier"}
# Scalars whose new type an identifier accepts.
IDENTIFIER_SCALARS = {"String", "Text", "Integer"}
SUPPORTED = {*SCALARS, *IDENTITY_FIELDS, "Status", "List", "Dict"}
# Field functions that hold text. An ``Identifier`` with ``identifier=True`` takes its
# type from the domain's settings instead.
TEXT_FIELDS = {"String", "Text", "Identifier"}
OTHER_FIELDS = {
    "Custom",
    "HasMany",
    "HasOne",
    "Reference",
    "ValueObject",
    "ValueObjectFromEntity",
    "ValueObjectList",
}
FIELD_KINDS = SUPPORTED | OTHER_FIELDS
FIELD_MODULES = {
    "protean.fields",
    "protean.fields.basic",
    "protean.fields.simple",
    "protean.fields.containers",
}
# The module that defines each function the pass writes.
WRITTEN_FUNCTIONS = {
    "auto": "protean.fields.simple",
    "field": "protean.fields.spec",
    "timestamp": "protean.fields.spec",
}
POSITIONAL = {
    "Auto": ("increment",),
    "Identifier": ("identifier",),
    "String": ("max_length", "min_length", "sanitize"),
    "Text": ("sanitize",),
    "Integer": ("min_value", "max_value"),
    "Float": ("min_value", "max_value"),
    "Decimal": ("min_value", "max_value", "precision", "scale"),
    "Status": ("enum_cls",),
    "List": ("content_type",),
    "Dict": ("value_type",),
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
IDENTITY_OPTIONS = {"identity_function", "identity_strategy", "identity_type"}
# Options that choose a role when true and have no effect when false.
ROLE_FLAGS = {"auto_now", "auto_now_add", "identifier", "increment"}


@dataclass
class _Call:
    kind: str
    call: ast.Call
    statement: ast.stmt
    cls: ast.ClassDef | None
    target: str | None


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
        return _Rewriter(module).run()


class _Rewriter:
    def __init__(self, module: ModuleContext) -> None:
        self.module = module
        self.source = module.source
        self.changes = ImportChanges()
        self.edits: list[Edit] = []
        self.forms: list[OldForm] = []
        self.rewritten: list[_Call] = []
        self.elements = Elements(module.scope)
        self.needed: set[str] = set()
        self.bindings = {name: self._binding(name) for name in WRITTEN_FUNCTIONS}
        self.names = {
            name: binding[0] if binding else name
            for name, binding in self.bindings.items()
        }

    def run(self) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        sites = self._calls()
        counts: dict[ast.stmt, int] = {}
        for site in sites:
            counts[site.statement] = counts.get(site.statement, 0) + 1
        for site in sites:
            self._rewrite_site(site, counts[site.statement] > 1)
        for name in sorted(self.needed):
            self.changes.require("protean.fields", name)
        if self.rewritten:
            self._remove_imports()
        self.forms.sort(
            key=lambda form: (_line(form), form.behaviour, form.finding.code)
        )
        return self.edits, self.forms, self.changes

    def _rewrite_site(self, site: _Call, several: bool) -> None:
        """Rewrite one call, or list it as left unchanged."""
        if several:
            self._leave(site, _several_calls_reason())
            return
        if site.cls is None or site.target is None:
            self._leave(site, _shared_type_reason())
            return
        if self._conditional_import(site.call.func):
            self._leave(site, _conditional_import_reason())
            return
        result = _Statement(self.module, site, self.elements, self.names).run()
        if result.text is None:
            self._leave(
                site, result.reason or "Left unchanged: rewrite this field by hand."
            )
            return
        if result.uses is not None and not self._bind(result.uses, site.cls):
            self._leave(site, _function_clash_reason(result.uses, self.names))
            return
        self.edits.append(
            Edit(
                self.source.start(site.statement),
                self.source.end(site.statement),
                result.text,
            )
        )
        self.rewritten.append(site)
        self.changes.extend(result.changes)
        self.forms.append(self._form(site, codes.OLD_FIELD_FUNCTION, result.text))
        for code, fix in result.behaviours:
            self.forms.append(self._form(site, code, fix, behaviour=True))

    def _bind(self, function: str, cls: ast.ClassDef) -> bool:
        """Ask for the import of ``function``, or return ``False`` when its name is taken."""
        binding = self.bindings[function]
        if binding is None or shadows(self.module, cls, binding[0]):
            return False
        if binding[1]:
            self.needed.add(function)
        return True

    def _calls(self) -> list[_Call]:
        found: list[_Call] = []

        def visit(node: ast.AST) -> None:
            if isinstance(node, ast.Call):
                kind = resolve_field(self.module, node.func)
                if kind is not None:
                    if kind in SUPPORTED:
                        found.append(self._site(node, kind))
                    return
            for child in ast.iter_child_nodes(node):
                visit(child)

        visit(self.source.tree)
        return found

    def _site(self, call: ast.Call, kind: str) -> _Call:
        statement = self.source.parents.get(call)
        while statement is not None and not isinstance(statement, ast.stmt):
            statement = self.source.parents.get(statement)
        assert isinstance(statement, ast.stmt)
        parent = self.source.parents.get(statement)
        cls = parent if isinstance(parent, ast.ClassDef) else None
        target = None
        if isinstance(statement, ast.Assign) and statement.value is call:
            if len(statement.targets) == 1 and isinstance(
                statement.targets[0], ast.Name
            ):
                target = statement.targets[0].id
        elif (
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and (
                statement.value is call
                or (statement.value is None and statement.annotation is call)
            )
        ):
            target = statement.target.id
        if cls is None:
            target = None
        return _Call(kind, call, statement, cls, target)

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

    def _conditional_import(self, expression: ast.expr) -> bool:
        parts = _dotted(expression)
        if not parts:
            return False
        root = parts[0]
        if root in self.module.scope.conditional_imports:
            return True
        return isinstance(expression, ast.Name) and any(
            module in FIELD_MODULES and not level and conditional
            for module, level, conditional in self.module.scope.star_imports
        )

    def _remove_imports(self) -> None:
        spans = [
            (self.source.start(site.statement), self.source.end(site.statement))
            for site in self.rewritten
        ]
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

    def _leave(self, site: _Call, reason: str) -> None:
        self.forms.append(self._form(site, codes.OLD_FIELD_FUNCTION, reason, left=True))

    def _form(
        self,
        site: _Call,
        code: str,
        remediation: str,
        *,
        left: bool = False,
        behaviour: bool = False,
    ) -> OldForm:
        return old_form(
            code,
            self.source.path,
            site.statement.lineno,
            detail=self.source.segment(site.statement),
            remediation=remediation,
            left=left,
            behaviour=behaviour,
        )


class _Statement:
    def __init__(
        self,
        module: ModuleContext,
        site: _Call,
        elements: Elements,
        names: dict[str, str],
    ) -> None:
        self.module = module
        self.site = site
        self.elements = elements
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
        if self.site.kind not in SUPPORTED:
            self.result.reason = _other_field_reason(self.site.kind)
            return self.result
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
        forbidden = present & LEAVE_OPTIONS
        if forbidden:
            name = min(forbidden)
            return f"Left unchanged: `{name}` needs its own rewrite. Write the new field statement by hand."
        unknown = present - ALLOWED_OPTIONS - {"enum_cls", "content_type", "value_type"}
        if self.site.kind == "Auto":
            unknown -= IDENTITY_OPTIONS | {"increment"}
        if unknown:
            name = min(unknown)
            return f"Left unchanged: `field()` does not declare `{name}`. Write the new field statement by hand."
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
            if value is None
            or (isinstance(value, ast.Constant) and value.value is None)
        ]
        if len(missing) != 1:
            return None
        return f"Left unchanged: a `Decimal` declares `precision` and `scale` together, and this call has no `{missing[0]}`. Add `{missing[0]}=` to the call, then run the command again."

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
        if self.site.kind == "Dict" and "value_type" in self.by_name:
            return "Left unchanged: a `Dict` value type needs the value-object rewrite. Write `dict[str, Any]`, or a shared value-object type, by hand."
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
        ) or self._indexed() is not False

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

    def _indexed(self) -> bool | None:
        cls = self.site.cls
        assert cls is not None and self.site.target is not None
        keywords = list(cls.keywords)
        for declaration in collect(self.module.scope).by_class.get(cls, []):
            keywords.extend(declaration.options)
        values = [keyword.value for keyword in keywords if keyword.arg == "indexes"]
        values.extend(_meta_indexes(cls))
        mentions = [
            _index_mentions(
                self.module,
                self.defaults.trusted,
                value,
                self.site.target,
                frozenset(),
            )
            for value in values
        ]
        if any(mention is True for mention in mentions):
            return True
        if any(mention is None for mention in mentions):
            return None
        return False

    def _set_enum(self) -> str | None:
        expression = self.by_name.get("enum_cls")
        if expression is None and "choices" in self.by_name:
            choices = self.by_name["choices"]
            if not isinstance(choices, (ast.List, ast.Tuple)):
                expression = choices
        if expression is None:
            return None
        assert self.site.cls is not None
        root = _dotted(expression)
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
            any_type = self.types.any()
            self.annotation = f"dict[str, {any_type}] | list[{any_type}]"
            return None
        self.annotation = self.types.scalar(self.site.kind)
        return None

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
        kind = resolve_field(
            self.module, content.func if isinstance(content, ast.Call) else content
        )
        if kind is not None:
            return self._protean_item(content, kind)
        return self._python_item(content)

    def _protean_item(
        self, content: ast.expr, kind: str
    ) -> tuple[str | None, str | None, str | None]:
        """Return the annotation of a Protean field used as a list item."""
        if kind in OTHER_FIELDS | IDENTITY_FIELDS or kind == "List":
            return (
                None,
                None,
                "Left unchanged: this item type needs the value-object and association rewrite. Write a shared item type by hand.",
            )
        if kind == "Status":
            return (
                None,
                None,
                "Left unchanged: an Enum item type needs a shared field type.",
            )
        if isinstance(content, ast.Call) and (content.args or content.keywords):
            return (
                None,
                None,
                "Left unchanged: an item type with options needs a shared field type. Declare the limits on that type.",
            )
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
            "Left unchanged: the pass cannot map this item type. Write a shared field type by hand.",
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
            self.annotation += " | None"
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
        if self.site.kind in {"List", "Dict"}:
            self.default_text = "list" if self.site.kind == "List" else "dict"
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
        text = f"{self.site.target}: {self.annotation}{assignment}"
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
            values.extend(("`{}`", "`[]`"))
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


def _replacement_names(edits: list[Edit]) -> set[str]:
    """Return the names loaded by statements that replace old field calls."""
    return {
        node.id
        for edit in edits
        for node in ast.walk(ast.parse(edit.text))
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }


def resolve_field(module: ModuleContext, expression: ast.expr) -> str | None:
    """Return the Protean field kind ``expression`` calls, if its import proves it."""
    if isinstance(expression, ast.Name):
        return _direct_field(module, expression)
    return _dotted_field(module, expression)


def _direct_field(module: ModuleContext, expression: ast.Name) -> str | None:
    """Resolve a field function imported under a local name."""
    if (
        expression.id in module.scope.module_names
        or module.scope.is_local(expression.id, expression)
        or _class_shadows(module, expression.id, expression)
    ):
        return None
    imported = module.scope.imported.get(expression.id)
    if imported is not None:
        if imported[1] or imported[0] not in FIELD_MODULES:
            return None
        return imported[2] if imported[2] in FIELD_KINDS else None
    if expression.id in FIELD_KINDS and any(
        imported_module in FIELD_MODULES and not level
        for imported_module, level, _conditional in module.scope.star_imports
    ):
        return expression.id
    return None


def _dotted_field(module: ModuleContext, expression: ast.expr) -> str | None:
    """Resolve a field function reached through an imported module."""
    parts = _dotted(expression)
    if len(parts) < 2 or parts[-1] not in FIELD_KINDS:
        return None
    root, *path = parts
    if (
        root in module.scope.module_names
        or module.scope.is_local(root, expression)
        or _class_shadows(module, root, expression)
    ):
        return None
    kind = path.pop()
    base = _imported_module(module, root)
    if base is None:
        return None
    source_module = ".".join([base, *path])
    return kind if source_module in FIELD_MODULES else None


def _class_shadows(module: ModuleContext, name: str, node: ast.AST) -> bool:
    """Return whether the class body whose scope holds ``node`` binds ``name``."""
    current = module.source.parents.get(node)
    while current is not None and not isinstance(current, (*FUNCTIONS, ast.ClassDef)):
        current = module.source.parents.get(current)
    return isinstance(current, ast.ClassDef) and class_binds(current, name)


def _imported_module(module: ModuleContext, root: str) -> str | None:
    """Return the absolute module that ``root`` binds."""
    imported = module.scope.imported.get(root)
    if imported is not None and not imported[1]:
        return ".".join(part for part in (imported[0], imported[2]) if part)
    return module.scope.modules.get(root)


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
) -> bool | None:
    """Return whether a readable ``indexes`` value names ``field_name``."""
    if isinstance(expression, ast.Name):
        if expression.id in seen:
            return None
        value = _index_binding(module, trusted, expression.id)
        if value is None:
            return None
        return _index_mentions(
            module, trusted, value, field_name, seen | {expression.id}
        )
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
        mentions = [
            _index_mentions(module, trusted, element, field_name, seen)
            for element in expression.elts
        ]
        if any(mention is True for mention in mentions):
            return True
        return None if any(mention is None for mention in mentions) else False
    if isinstance(expression, ast.Call) and _name(expression.func) == "Index":
        return any(
            isinstance(argument, ast.Constant) and argument.value == field_name
            for argument in expression.args
        )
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
    parts = _dotted(expression)
    return parts[-1] if parts else None


def _dotted(node: ast.AST) -> list[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return []


def _shared_type_reason() -> str:
    return "Left unchanged: a field call outside a class field statement becomes a shared field type. Declare that type, then reference it here."


def _other_field_reason(kind: str) -> str:
    return f"Left unchanged: `{kind}` needs the value-object, association or custom-field rewrite. Write its new field form by hand."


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
