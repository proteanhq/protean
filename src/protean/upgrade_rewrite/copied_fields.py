"""Copy the fields of an entity as the statements of a value object class.

Each statement still reads the names of the entity's module. ``moved_names`` gives
them their spelling in the module that holds the class.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field

from protean.upgrade_rewrite.annotation_shapes import Shape, refuses_empty
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import (
    IMPLICIT_ID,
    ClassRef,
    IdentifierField,
    is_false,
    is_none,
)
from protean.upgrade_rewrite.field_catalog import CatalogField, FieldCatalog, Role
from protean.upgrade_rewrite.field_names import (
    ASSOCIATIONS,
    TEXT_FIELDS,
    FieldCall,
    bound_arguments,
    entity_projections,
    field_value,
    quoted_expression,
    quoted_text,
    resolve_from,
)
from protean.upgrade_rewrite.field_roles import linked_identity
from protean.upgrade_rewrite.field_values import FieldValue
from protean.upgrade_rewrite.identity import identity_settings
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.moved_names import FIELD, LeftUnchanged
from protean.upgrade_rewrite.scope import class_bindings, dotted
from protean.upgrade_rewrite.source import SourceFile

# The limits that the written class shares with the entity.
_LIMITS = {
    "choices",
    "greater_than",
    "less_than",
    "max_length",
    "max_value",
    "min_length",
    "min_value",
    "precision",
    "scale",
}
# Arguments that decide on an empty value in place of the type.
_LENGTH_RULES = {"choices", "min_length"}
_DEFAULTS = {"default", "default_factory"}
_CONVERSIONS = {"converter", "serializer"}
# The arguments that name the type of an old field.
_TYPES = {"content_type", "enum_cls", "python_type", "value_object_cls", "value_type"}
# The Pydantic functions that ``Custom`` takes, which become its conversions.
_CUSTOM_FUNCTIONS = {"validators", "serializers"}
_TIME_FLAGS = ("auto_now", "auto_now_add")


@dataclass
class CopiedField:
    """The new statement of one field, or the child class that it holds."""

    name: str
    # The statement that the names of ``text`` are read at, and its module.
    module: ModuleContext
    statement: ast.stmt
    text: str = ""
    changes: ImportChanges = field(default_factory=ImportChanges)
    # The identity type of a field that holds one, in place of ``text``.
    identity: str | None = None
    # The child entity of an association, in place of ``text``.
    child: ClassRef | None = None
    several: bool = False
    # The generated class made a new value for an absent field, and the copy gives ``None``.
    generated: bool = False
    # The empty values that the copy refuses, and the entity and generated class accepted.
    refuses: list[str] = field(default_factory=list)
    # The copy holds an Enum member, and the generated class held its value.
    holds_member: bool = False


@dataclass
class Translation:
    """The new statement of one field, or the reason that it has none."""

    text: str | None = None
    reason: str | None = None
    changes: ImportChanges = field(default_factory=ImportChanges)
    refuses: list[str] = field(default_factory=list)
    holds_member: bool = False


@dataclass(frozen=True)
class Copy:
    """What the copy of a field takes from the entity beside the arguments of its call."""

    # The identity type of a field that holds one.
    identity: str | None
    # The entity's field refused "", and its optional copy has to state that.
    refuses_empty: bool


# Translate a reduced field call.
Translate = Callable[[ModuleContext, FieldCall, Copy], Translation]


class FieldCopier:
    """Read the fields that ``value_object_from_entity()`` copies from an entity."""

    def __init__(self, catalog: FieldCatalog, translate: Translate) -> None:
        self.catalog = catalog
        self.classes = catalog.classes
        self.links = catalog.links
        self.translate = translate

    def copy(self, ref: ClassRef, exclude: frozenset[str]) -> list[CopiedField]:
        """Return the copied fields of ``ref`` in declaration order, those of its bases first.

        Raises:
            LeftUnchanged: The source does not settle a field.
        """
        for each in [ref, *self.classes.ancestors(ref)]:
            if not self.classes.bases(each)[1]:
                raise LeftUnchanged(
                    f"the source does not show each base class of `{each.name}`, which can add fields. Write the class by hand."
                )
        found = self._added_identifier(ref, exclude)
        fields = self.catalog.fields(ref)
        for name, (holder, statement) in self._declarations(ref).items():
            if name in exclude or name.startswith("_"):
                continue
            try:
                copied = self._copied(holder, statement, fields.get(name), name)
            except LeftUnchanged as exc:
                raise LeftUnchanged(f"field `{name}` of `{ref.name}`: {exc}") from exc
            if copied is not None:
                found.append(copied)
        return found

    def _declarations(self, ref: ClassRef) -> dict[str, tuple[ClassRef, ast.stmt]]:
        """Return the statement that decides each name of ``ref``, in the order of the first one."""
        found: dict[str, tuple[ClassRef, ast.stmt]] = {}
        for each in reversed([ref, *self.classes.ancestors(ref)]):
            for statement, names in class_bindings(each.cls):
                for name in names:
                    found[name] = each, statement
        return found

    def _added_identifier(
        self, ref: ClassRef, exclude: frozenset[str]
    ) -> list[CopiedField]:
        """Return the ``id`` that Protean adds to an entity that declares no identifier."""
        identifier = self.classes.identifier(ref)
        if identifier is None:
            raise LeftUnchanged(
                f"the source does not settle the identifier of `{ref.name}`. Write the class by hand."
            )
        elements = self.classes.elements(ref.module)
        added = elements.option(ref.cls, "auto_add_id_field")
        if (
            identifier is not IMPLICIT_ID
            or "id" in exclude
            or self.classes.abstract(ref)
            or (added is not None and is_false(added))
        ):
            return []
        identity = self._identity(ref.module, IMPLICIT_ID)
        return [CopiedField("id", ref.module, ref.cls, identity=identity)]

    def _identity(self, module: ModuleContext, identifier: IdentifierField) -> str:
        settings = identity_settings(self.classes.project, module.source.path)
        found = linked_identity(identifier, settings)
        if found is None:
            raise LeftUnchanged(
                f"the source does not settle the identity type of `{identifier.name}`. Write the class by hand, with `str`, `int` or `uuid.UUID` as its type."
            )
        return found[0]

    def _copied(
        self,
        holder: ClassRef,
        statement: ast.stmt,
        declared: CatalogField | None,
        name: str,
    ) -> CopiedField | None:
        """Return the copy of one name, or ``None`` when it is no copied field."""
        if isinstance(statement, ast.FunctionDef):
            return self._computed(holder, statement)
        if (
            declared is None
            or declared.role is Role.REFERENCE
            or self.links.deleted(statement) is not None
        ):
            return None
        if statement not in holder.cls.body:
            raise LeftUnchanged(
                "a block inside the class body declares it. Write the class by hand."
            )
        if declared.old:
            assert declared.value is not None
            return self._old(holder, statement, declared, declared.value)
        if not isinstance(statement, ast.AnnAssign):
            raise LeftUnchanged(
                "the source does not show whether it is a field. Write the class by hand."
            )
        copied = CopiedField(name, holder.module, statement)
        if declared.role in {Role.CHILD, Role.CHILDREN}:
            copied.child = declared.target
            copied.several = declared.role is Role.CHILDREN
            return copied
        return self._annotated(copied, statement, declared)

    def _computed(
        self, holder: ClassRef, method: ast.FunctionDef
    ) -> CopiedField | None:
        """Return the plain field of a ``@computed`` method, or ``None`` for another method."""
        modules = {"protean.fields", "protean.fields.computed"}
        if not any(
            resolve_from(holder.module, each, {"computed"}, modules)
            for each in method.decorator_list
        ):
            return None
        if method.returns is None:
            raise LeftUnchanged(
                "the `@computed` method states no return type. Annotate the type it returns, then run the command again."
            )
        returned = _expression(holder.module.source, method.returns)
        text = f"{method.name}: {returned}"
        return CopiedField(method.name, holder.module, method, text)

    # --- fields in the old form ---------------------------------------------

    def _old(
        self,
        holder: ClassRef,
        statement: ast.stmt,
        declared: CatalogField,
        value: FieldValue,
    ) -> CopiedField:
        module = holder.module
        call = value.call
        arguments = bound_arguments(value.kind, call)
        if (
            arguments is None
            or value.module.source is not module.source
            or field_value(statement) is not call
        ):
            raise LeftUnchanged(
                "the field statement holds no field call that the command can read. Write the class by hand."
            )
        if entity_projections(module, call):
            raise LeftUnchanged(
                "it is a value object made from an entity itself. Rewrite that field first, then run the command again."
            )
        copied = CopiedField(declared.name, module, statement)
        if value.kind in ASSOCIATIONS:
            child = self.links.element(module, value.kind, call, statement)
            if isinstance(child, str):
                raise LeftUnchanged(_reason(child))
            copied.child, copied.several = child, value.kind == "HasMany"
            return copied
        identifies = _flag(arguments, "identifier")
        identity = None
        if value.kind == "Auto" or (value.kind == "Identifier" and identifies):
            _refuse_increment(arguments)
            stated = IdentifierField(
                declared.name, declared.name, value.kind, arguments
            )
            identity = self._identity(module, stated)
            copied.generated = (
                value.kind == "Auto"
                and not identifies
                and not _flag(arguments, "unique")
            )
        kept = _LIMITS | _TYPES
        if value.kind == "Custom":
            kept |= _CUSTOM_FUNCTIONS
        optional = (
            identity is not None
            or identifies
            or _flag(arguments, "unique")
            or any(_flag(arguments, name) for name in _TIME_FLAGS)
        )
        if not optional:
            kept |= _DEFAULTS | {"required"}
        site = _reduced(holder, statement, declared.name, value, arguments, kept)
        floor = _loses_floor(value.kind, arguments, identity, optional=optional)
        copy = Copy(identity, floor)
        written = self.translate(module, site, copy)
        if written.text is None:
            raise LeftUnchanged(_reason(written.reason or "Write the class by hand."))
        copied.text, copied.changes = written.text, written.changes
        copied.refuses, copied.holds_member = written.refuses, written.holds_member
        return copied

    # --- fields in the annotation form ---------------------------------------

    def _annotated(
        self, copied: CopiedField, statement: ast.AnnAssign, declared: CatalogField
    ) -> CopiedField:
        source = copied.module.source
        annotation = _expression(source, statement.annotation)
        assert declared.shape is not None
        if self._fills(copied.module, statement.annotation, statement):
            raise LeftUnchanged(
                "its shared type sets a role that a value object refuses, such as `auto()` or `identifier=True`. Write the class by hand."
            )
        call = declared.value
        if call is None:
            assigned = statement.value
            default = (
                f" = {_expression(source, assigned)}" if assigned is not None else ""
            )
            copied.text = f"{copied.name}: {annotation}{default}"
            return copied
        arguments = bound_arguments(call.kind, call.call)
        if arguments is None or statement.value is not call.call:
            raise LeftUnchanged(
                "the field statement holds no field call that the command can read. Write the class by hand."
            )
        identifies = _flag(arguments, "identifier")
        keyed = identifies or _flag(arguments, "unique")
        optional = call.kind in {"auto", "timestamp"} or keyed
        copied.generated = call.kind == "auto" and not keyed
        kept = _LIMITS | _CONVERSIONS | (set() if optional else _DEFAULTS)
        options = [
            f"{name}={_expression(source, value)}"
            for name, value in arguments.items()
            if name in kept
        ]
        if optional:
            options += self._floor(copied.module, statement, declared, arguments)
            annotation = _with_none(statement.annotation, annotation, declared.shape)
            if options:
                options.append("default=None")
        assigned_text = " = None" if optional else ""
        if options:
            assigned_text = f" = {FIELD}({', '.join(options)})"
        copied.text = f"{copied.name}: {annotation}{assigned_text}"
        return copied

    def _floor(
        self,
        module: ModuleContext,
        statement: ast.AnnAssign,
        declared: CatalogField,
        arguments: dict[str, ast.expr],
    ) -> list[str]:
        """Return the option that keeps an optional copy refusing an empty value.

        ``str`` refuses ``""``, and ``str | None`` accepts it.
        """
        assert declared.shape is not None and declared.value is not None
        if declared.shape.accepts_none or _LENGTH_RULES & arguments.keys():
            return []
        required = declared.value.kind == "field" and not _DEFAULTS & arguments.keys()
        annotation = statement.annotation
        refuses = refuses_empty(
            self.classes, module, annotation, statement, required=required
        )
        return ["min_length=1"] if refuses else []

    def _fills(
        self, module: ModuleContext, annotation: ast.AST, at: ast.stmt, depth: int = 0
    ) -> bool:
        """Return whether ``annotation``, or a shared type it names, sets a role.

        A role is a call of ``auto()`` or ``timestamp()``, or an ``identifier``
        or ``unique`` argument other than ``False``.
        """
        for node in ast.walk(annotation):
            if isinstance(node, ast.Call) and _sets_role(node):
                return True
            if not isinstance(node, (ast.Name, ast.Attribute)) or depth > _DEEPEST:
                continue
            for binding in self.classes.fields.bindings(module, node, at):
                alias = binding.node
                if (
                    binding.module is not None
                    and isinstance(alias, (ast.TypeAlias, ast.Assign, ast.AnnAssign))
                    and alias.value is not None
                    and self._fills(binding.module, alias.value, alias, depth + 1)
                ):
                    return True
        return False


# The shared types that ``_fills`` follows one after the other.
_DEEPEST = 10


def _sets_role(call: ast.Call) -> bool:
    if dotted(call.func)[-1:] in (["auto"], ["timestamp"]):
        return True
    return any(
        keyword.arg in {"identifier", "unique"} and not is_false(keyword.value)
        for keyword in call.keywords
    )


def _flag(arguments: dict[str, ast.expr], name: str) -> bool:
    """Return whether the option ``name`` is on."""
    value = arguments.get(name)
    if value is None or is_false(value):
        return False
    if isinstance(value, ast.Constant) and value.value is True:
        return True
    raise LeftUnchanged(
        f"the source does not settle `{name}`. Write `{name}=True` or remove the argument, then run the command again."
    )


def _loses_floor(
    kind: str, arguments: dict[str, ast.expr], identity: str | None, *, optional: bool
) -> bool:
    """Return whether the copy of an old field would accept the ``""`` the field refused.

    Required text with no length rule of its own refuses ``""``. An ``optional`` copy
    drops ``required``.
    """
    required = arguments.get("required")
    return (
        optional
        and kind in TEXT_FIELDS
        and identity in {None, "string"}
        and not _LENGTH_RULES & arguments.keys()
        and required is not None
        and not is_none(required)
        and _flag(arguments, "required")
    )


def _refuse_increment(arguments: dict[str, ast.expr]) -> None:
    if _flag(arguments, "increment"):
        raise LeftUnchanged(
            "the new form has no `increment`. Rewrite the field by hand first, then run the command again."
        )


def _reduced(
    holder: ClassRef,
    statement: ast.stmt,
    name: str,
    value: FieldValue,
    arguments: dict[str, ast.expr],
    kept: set[str],
) -> FieldCall:
    """Return the field call with only the ``kept`` arguments, each at its own place in the source."""
    keywords = [
        ast.copy_location(ast.keyword(argument, given), given)
        for argument, given in arguments.items()
        if argument in kept
    ]
    call = ast.copy_location(ast.Call(value.call.func, [], keywords), value.call)
    return FieldCall(value.kind, call, statement, holder.cls, holder.cls, name)


def _expression(source: SourceFile, node: ast.expr) -> str:
    """Return the text of ``node``, in parentheses when it does not parse without them."""
    text = source.segment(node)
    return text if quoted_expression(text) is not None else f"({text})"


def _with_none(annotation: ast.expr, text: str, shape: Shape) -> str:
    """Return the annotation ``text`` with ``None`` allowed."""
    if shape.accepts_none:
        return text
    if isinstance(annotation, ast.Constant):
        return quoted_text(f"{annotation.value!s} | None")
    return f"{text} | None"


def _reason(text: str) -> str:
    """Return the reason that follows ``Left unchanged:`` in ``text``."""
    return text.removeprefix("Left unchanged: ")
