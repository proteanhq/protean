"""List the fields that each element class of a project declares, in the old and the new form.

The rules in ``report_rules`` look up the names they find at a call, an attribute or a
query here.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import Enum, auto

from protean.core.aggregate import BaseAggregate
from protean.upgrade_rewrite.annotation_shapes import Shape, ShapeReader
from protean.upgrade_rewrite.associations import Links
from protean.upgrade_rewrite.classes import ClassRef, literal_name
from protean.upgrade_rewrite.field_names import (
    FIELD_KINDS,
    bound_arguments,
    element_expression,
    is_class_variable,
)
from protean.upgrade_rewrite.field_values import FieldValue, Other
from protean.upgrade_rewrite.scope import class_bindings, dotted

# The element kinds whose classes declare fields.
FIELD_HOLDERS = {
    "Aggregate",
    "Command",
    "Entity",
    "Event",
    "ProcessManager",
    "Projection",
    "Query",
    "ValueObject",
}


class Role(Enum):
    """What a field holds."""

    PLAIN = auto()
    VALUE_OBJECT = auto()
    CHILD = auto()
    CHILDREN = auto()
    REFERENCE = auto()
    # A dict, a list or another collection.
    CONTAINER = auto()
    # The source does not show what the field holds.
    UNSETTLED = auto()


OBJECTS = {Role.VALUE_OBJECT, Role.CHILD, Role.CHILDREN}
_OLD_ROLES = {
    "Dict": Role.CONTAINER,
    "HasMany": Role.CHILDREN,
    "HasOne": Role.CHILD,
    "List": Role.CONTAINER,
    "Reference": Role.REFERENCE,
    "ValueObject": Role.VALUE_OBJECT,
    "ValueObjectFromEntity": Role.UNSETTLED,
    "ValueObjectList": Role.CONTAINER,
}


@dataclass(frozen=True, eq=False)
class CatalogField:
    """One field that a class body declares."""

    name: str
    role: Role
    holder: ClassRef
    statement: ast.stmt
    # The field call that the statement stands for, if it is one.
    value: FieldValue | None = None
    # What the annotation allows, for a field in the new form.
    shape: Shape | None = None
    # The class of an object field, and the name that the source gives it.
    target: ClassRef | None = None
    label: str = ""

    @property
    def arguments(self) -> dict[str, ast.expr]:
        """Return the arguments of the field call by name, empty for a call the source leaves open."""
        if self.value is None:
            return {}
        return bound_arguments(self.value.kind, self.value.call) or {}

    @property
    def old(self) -> bool:
        """Return whether an old field function declares the field."""
        return self.value is not None and self.value.kind in FIELD_KINDS

    @property
    def stored(self) -> str | None:
        """Return the ``referenced_as`` of an old field, or ``""`` when it has none.

        A call that unpacks its arguments gives ``""`` too. ``None`` means that the
        value is not a string literal.
        """
        return literal_name(self.arguments.get("referenced_as")) if self.old else ""


@dataclass(frozen=True)
class Flattened:
    """A value object attribute under the name that Protean 0.18 stored it by."""

    field: str
    attribute: str
    label: str


class FieldCatalog:
    """Answer which fields a class has, and what a name stands for across the project."""

    def __init__(self, links: Links) -> None:
        self.links = links
        self.classes = links.classes
        self.shapes = ShapeReader(self.classes)
        self._own: dict[ast.ClassDef, dict[str, CatalogField | None]] = {}
        self._fields: dict[ast.ClassDef, dict[str, CatalogField]] = {}
        self.holders = [
            ref
            for ref in self.classes.all_classes()
            if self.classes.kind(ref) in FIELD_HOLDERS
        ]
        # ``id``, the link names, the private attributes that Protean gives an aggregate,
        # and each name that a class in ``holders`` or one of its project bases binds.
        self.correct = {
            "id",
            *links.child_names(),
            *BaseAggregate.__private_attributes__,
        }
        # The names a query can use: links, and fields other than a ``Reference``.
        self.queryable: set[str] = set()
        # The names of fields that can hold a dict.
        self.containers: set[str] = set()
        self.objects: dict[str, list[CatalogField]] = {}
        self.flattened: dict[str, list[Flattened]] = {}
        # The declared names of the fields that ``referenced_as`` stores under a name.
        # Fields of a value object, ``Reference`` fields and ``OBJECTS`` are left out.
        self.stored: dict[str, list[str]] = {}
        # The link names of the ``Reference`` fields of a name.
        self.links_of: dict[str, list[str]] = {}
        for ref in self.holders:
            self._index(ref)

    # --- the fields of a class -------------------------------------------

    def fields(self, ref: ClassRef) -> dict[str, CatalogField]:
        """Return the fields of ``ref`` by name, those of its project bases included."""
        if ref.cls not in self._fields:
            found: dict[str, CatalogField | None] = {}
            for each in [ref, *self.classes.ancestors(ref)]:
                for name, declared in self._own_names(each).items():
                    found.setdefault(name, declared)
            self._fields[ref.cls] = {
                name: declared for name, declared in found.items() if declared
            }
        return self._fields[ref.cls]

    def _own_names(self, ref: ClassRef) -> dict[str, CatalogField | None]:
        """Return each name that the body of ``ref`` binds, with its field or ``None``."""
        if ref.cls not in self._own:
            found: dict[str, CatalogField | None] = {}
            for statement, names in class_bindings(ref.cls):
                for name in names:
                    found[name] = self._field(ref, statement, name)
            self._own[ref.cls] = found
        return self._own[ref.cls]

    def _field(
        self, ref: ClassRef, statement: ast.stmt, name: str
    ) -> CatalogField | None:
        """Return the field that ``statement`` declares as ``name``, or ``None`` for no field."""
        if name.startswith("_"):
            return None
        reading = self.classes.fields.statement(ref.module, statement)
        value = reading if isinstance(reading, FieldValue) else None
        if value is not None and value.kind in FIELD_KINDS:
            return self._old_field(ref, statement, name, value)
        if isinstance(statement, ast.AnnAssign):
            return self._new_field(
                ref, statement, name, value, settled=reading is not Other.UNSETTLED
            )
        if reading is Other.NO_FIELD:
            return None
        return CatalogField(name, Role.UNSETTLED, ref, statement, value)

    def _old_field(
        self, ref: ClassRef, statement: ast.stmt, name: str, value: FieldValue
    ) -> CatalogField:
        role = _OLD_ROLES.get(value.kind, Role.PLAIN)
        if value.kind == "Custom":
            stated = CatalogField(name, role, ref, statement, value)
            python_type = stated.arguments.get("python_type")
            role = Role.UNSETTLED
            if python_type is not None:
                shape = self.shapes.read(value.module, python_type, statement)
                role = self._role(shape)[0]
        if role not in {*OBJECTS, Role.REFERENCE}:
            return CatalogField(name, role, ref, statement, value)
        target, label = self._old_target(ref, statement, value)
        return CatalogField(
            name, role, ref, statement, value, target=target, label=label
        )

    def _old_target(
        self, ref: ClassRef, statement: ast.stmt, value: FieldValue
    ) -> tuple[ClassRef | None, str]:
        """Return the class that an element field names, and the name in the source."""
        expression = element_expression(value.kind, value.call)
        if expression is None:
            return None, "..."
        at = statement if value.module.source is ref.module.source else value.call
        target = self.shapes.named(value.module, expression, at)
        if target is not None:
            return target, target.name
        text = (
            str(expression.value)
            if isinstance(expression, ast.Constant)
            else ".".join(dotted(expression))
        )
        return None, text.rpartition(".")[2] or "..."

    def _new_field(
        self,
        ref: ClassRef,
        statement: ast.AnnAssign,
        name: str,
        value: FieldValue | None,
        *,
        settled: bool,
    ) -> CatalogField | None:
        """Return the field that an annotation declares, or ``None`` for a ``ClassVar``."""
        annotation = statement.annotation
        if is_class_variable(annotation):
            return None
        shape = self.shapes.read(ref.module, annotation, statement)
        role, target = self._role(shape)
        shape.settled &= settled
        label = target.name if target is not None else ""
        return CatalogField(name, role, ref, statement, value, shape, target, label)

    def _role(self, shape: Shape) -> tuple[Role, ClassRef | None]:
        """Return the role of a field with ``shape``, and the class of its object."""
        for each in shape.items:
            if self.classes.kind(each) == "Entity":
                return Role.CHILDREN, each
        if shape.collection:
            return Role.CONTAINER, None
        for each in shape.classes:
            kind = self.classes.kind(each)
            if kind in {"Entity", "ValueObject"}:
                role = Role.CHILD if kind == "Entity" else Role.VALUE_OBJECT
                return role, each
        return (Role.PLAIN if shape.settled else Role.UNSETTLED), None

    # --- names across the project ----------------------------------------

    def _index(self, ref: ClassRef) -> None:
        """Add the names that ``ref`` and its project bases bind."""
        for each in [ref, *self.classes.ancestors(ref)]:
            self.correct.update(self._own_names(each))
        value_object = self.classes.kind(ref) == "ValueObject"
        for declared in self.fields(ref).values():
            if declared.role is Role.REFERENCE:
                self._index_link(declared)
                continue
            self.queryable.add(declared.name)
            if declared.role in {Role.CONTAINER, Role.UNSETTLED}:
                self.containers.add(declared.name)
            elif declared.role in OBJECTS:
                self.objects.setdefault(declared.name, []).append(declared)
            stored = declared.stored
            if not stored or value_object or declared.role in OBJECTS:
                continue
            if stored != declared.name:
                _add(self.stored, stored, declared.name)
        for name, found in self.flattened_on(ref).items():
            for flattened in found:
                _add(self.flattened, name, flattened)

    def _index_link(self, reference: CatalogField) -> None:
        link = self.link(reference)
        if link:
            self.correct.add(link)
            self.queryable.add(link)
            _add(self.links_of, reference.name, link)

    def link(self, reference: CatalogField) -> str | None:
        """Return the attribute that holds the identifier of a ``Reference``, or ``None`` when unsettled."""
        if reference.stored or reference.stored is None:
            return reference.stored
        identifier = (
            self.classes.identifier(reference.target) if reference.target else None
        )
        return f"{reference.name}_{identifier.attribute}" if identifier else None

    def flattened_on(self, ref: ClassRef) -> dict[str, list[Flattened]]:
        """Return the flattened value object names that Protean 0.18 gave ``ref``."""
        found: dict[str, list[Flattened]] = {}
        for declared in self.fields(ref).values():
            if declared.role is not Role.VALUE_OBJECT or declared.target is None:
                continue
            for attribute in self.fields(declared.target).values():
                stored = attribute.stored
                if stored is not None:
                    name = stored or f"{declared.name}_{attribute.name}"
                    entry = Flattened(declared.name, attribute.name, declared.label)
                    _add(found, name, entry)
        return found


def links_catalog(links: Links) -> FieldCatalog:
    """Return the field catalogue of the project of ``links``, building it once."""
    project = links.classes.project
    if project.catalog is None:
        project.catalog = FieldCatalog(links)
    return project.catalog


def _add[T](index: dict[str, list[T]], name: str, value: T) -> None:
    values = index.setdefault(name, [])
    if value not in values:
        values.append(value)


def labels(fields: Iterable[CatalogField]) -> Iterator[CatalogField]:
    """Yield the first of ``fields`` for each class name, lists of children apart from the rest."""
    seen = set()
    for each in fields:
        key = (each.role is Role.CHILDREN, each.label)
        if key not in seen:
            seen.add(key)
            yield each
