"""Find each element attribute that stores the value of a field."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import cached_property

from protean.upgrade_rewrite.associations import Links, plain_annotation
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.field_names import (
    declared_name,
    element_expression,
    resolve_field,
)
from protean.upgrade_rewrite.held_types import HeldTypes, Unsettled
from protean.upgrade_rewrite.scope import assigned_names, class_bindings, last_name

# The element kinds that a database stores.
STORED_KINDS = {"Aggregate", "Entity", "Projection"}


@dataclass(frozen=True)
class Place:
    """An attribute of a stored element, by the name a database model gives it."""

    element: ClassRef
    attribute: str


@dataclass(frozen=True)
class _Embedding:
    """A field that holds a value object."""

    # ``None`` for a field that no class body declares.
    owner: ClassRef | None
    name: str | None
    # ``None`` when the source does not settle the value object.
    target: ClassRef | None
    # The last part of the name that the field gives its value object.
    label: str
    # The field's type, when ``target`` is ``None``.
    unsettled: Unsettled | None = None


class StoredPlaces:
    """Answer where the elements of a project store a field of a class."""

    def __init__(self, links: Links) -> None:
        self.links = links
        self.classes = links.classes

    def of(self, owner: ClassRef, name: str) -> list[Place] | str:
        """Return each attribute that stores the field ``name`` of ``owner``.

        The list is empty for a field of a message or a process manager, and of a
        value object that no aggregate, entity or projection holds in a field of
        its own. Text says why the source does not settle the attributes, or
        that no concrete element takes the field.
        """
        holders = [owner, *self.inheritors(owner, name)]
        found: dict[Place, None] = {}
        kinds = set()
        for holder in holders:
            kind = self.classes.kind(holder)
            abstract = self.abstract(holder)
            if kind in STORED_KINDS and abstract is None:
                return f"the source does not settle whether `{holder.name}` is abstract"
            if abstract and kind in STORED_KINDS:
                continue
            kinds.add(kind)
            if kind in STORED_KINDS:
                found[Place(holder, name)] = None
            elif kind == "ValueObject":
                places = self._embedded(holder, name)
                if isinstance(places, str):
                    return places
                found.update(dict.fromkeys(places))
        if kinds <= {None}:
            return f"no element that extends `{owner.name}` stores this field"
        return list(found)

    def inheritors(self, owner: ClassRef, name: str) -> list[ClassRef]:
        """Return each class that takes the field ``name`` from ``owner``."""
        found = [owner]
        waiting = [
            each
            for each in self.classes.descendants(owner)
            if not any(name in names for _, names in class_bindings(each.cls))
        ]
        while True:
            reached = [
                each
                for each in waiting
                if any(base in found for base in self.classes.bases(each)[0])
            ]
            if not reached:
                return found[1:]
            found.extend(reached)
            waiting = [each for each in waiting if each not in reached]

    def abstract(self, ref: ClassRef) -> bool | None:
        """Return whether ``ref`` is abstract, or ``None`` when no constant says."""
        elements = self.classes.elements(ref.module)
        if not elements.sets(ref.cls, "abstract"):
            return False
        value = elements.option(ref.cls, "abstract")
        return True if isinstance(value, ast.Constant) else None

    def embedded_names(self, element: ClassRef) -> set[str]:
        """Return the default stored name of each value object attribute of ``element``."""
        holders = [element, *self.classes.ancestors(element)]
        return {
            f"{embedding.name}_{name}"
            for embedding in self._embeddings
            if embedding.owner in holders and embedding.target is not None
            for each in [embedding.target, *self.classes.ancestors(embedding.target)]
            for name in assigned_names(each.cls)
        }

    def _embedded(self, value_object: ClassRef, name: str) -> list[Place] | str:
        """Return each attribute that stores ``name`` for an embedded ``value_object``."""
        found: list[Place] = []
        held = self._held.holder(value_object)
        if held is not None:
            expression = " ".join(ast.unparse(held.expression).split())
            return (
                f"a field takes its type from `{expression}`, which can be "
                f"`{value_object.name}`, and the source does not settle it"
            )
        for embedding in self._embeddings:
            if embedding.target is None and embedding.label == value_object.name:
                return (
                    f"a field names `{embedding.label}`, and the source does not "
                    "settle which class that is"
                )
            if embedding.target != value_object:
                continue
            if embedding.owner is None or embedding.name is None:
                return (
                    f"a call embeds `{value_object.name}`, and the source does not "
                    "settle which field holds it"
                )
            elements = self._embedders(embedding.owner, embedding.name)
            if isinstance(elements, str):
                return elements
            found.extend(Place(each, f"{embedding.name}_{name}") for each in elements)
        return found

    def _embedders(self, owner: ClassRef, name: str) -> list[ClassRef] | str:
        """Return each element that has the value object field ``name`` of ``owner``."""
        holders = [owner, *self.inheritors(owner, name)]
        elements = [e for e in holders if self.classes.kind(e) in STORED_KINDS]
        for each in elements:
            if self.abstract(each) is None:
                return f"the source does not settle whether `{each.name}` is abstract"
        concrete = [each for each in elements if not self.abstract(each)]
        if not concrete and (
            elements or all(self.classes.kind(each) is None for each in holders)
        ):
            return f"no element that extends `{owner.name}` stores its `{name}`"
        return concrete

    @cached_property
    def _held(self) -> HeldTypes:
        fields = [each.unsettled for each in self._embeddings if each.unsettled]
        return HeldTypes(self.classes, fields)

    @cached_property
    def _embeddings(self) -> list[_Embedding]:
        found: dict[_Embedding, None] = {}
        for source in self.classes.sources():
            module = self.classes.module(source)
            found.update(dict.fromkeys(self._called(module)))
            for node in ast.walk(source.tree):
                if isinstance(node, ast.ClassDef):
                    ref = ClassRef(module, node)
                    found.update(dict.fromkeys(self._annotated(ref)))
                    found.update(dict.fromkeys(self._unread_calls(ref)))
        return list(found)

    def _called(self, module: ModuleContext) -> list[_Embedding]:
        """Return each field of ``module`` that a ``ValueObject(...)`` call declares."""
        found = []
        for site in self.links.calls(module):
            if site.kind == "ValueObject":
                owner = ClassRef(module, site.cls) if site.cls is not None else None
                named = element_expression(site.kind, site.call)
                found.append(
                    self._embedding(
                        module, owner, site.target, named or site.call, site.statement
                    )
                )
        return found

    def _embedding(
        self,
        module: ModuleContext,
        owner: ClassRef | None,
        name: str | None,
        named: ast.expr,
        at: ast.stmt,
    ) -> _Embedding:
        target = self.classes.resolve(module, named, at)
        unsettled = Unsettled(module, named, at) if target is None else None
        return _Embedding(owner, name, target, last_name(named), unsettled)

    def _unread_calls(self, owner: ClassRef) -> list[_Embedding]:
        """Return each attribute of an element that a call the command cannot read declares.

        ``VO = ValueObject`` makes ``home = VO(Address)`` such an attribute.
        """
        if self.classes.kind(owner) is None:
            return []
        module = owner.module
        return [
            self._embedding(
                module, owner, declared_name(statement), statement.value, statement
            )
            for statement, _ in class_bindings(owner.cls)
            if isinstance(statement, ast.Assign)
            and isinstance(statement.value, ast.Call)
            and resolve_field(module, statement.value.func) is None
            and self.classes.resolve(module, statement.value.func, statement) is None
        ]

    def _annotated(self, owner: ClassRef) -> list[_Embedding]:
        """Return each field of ``owner`` whose annotation names a value object, or a type that the source does not settle."""
        found = []
        for statement, _ in class_bindings(owner.cls):
            if not isinstance(statement, ast.AnnAssign):
                continue
            named = plain_annotation(statement.annotation)
            if named is None:
                continue
            name = declared_name(statement)
            embedding = self._embedding(owner.module, owner, name, named, statement)
            if (
                embedding.target is None
                or self.classes.kind(embedding.target) == "ValueObject"
            ):
                found.append(embedding)
        return found
