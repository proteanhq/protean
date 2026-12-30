"""Fields that link an entity to other entities."""

import copy
import operator
from abc import abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import takewhile
from typing import TYPE_CHECKING, Any, NoReturn, Self, SupportsIndex, cast, override

from protean import exceptions
from protean.exceptions import ValidationError
from protean.utils.globals import _uow_context_stack, current_domain
from protean.utils.inflection import underscore
from protean.utils.reflection import (
    association_fields,
    fields,
    id_field,
)

from .base import Field, FieldBase, dict_refusal_message
from .mixins import FieldCacheMixin, FieldDescriptorMixin
from .tempdata import (
    HasManyChanges,
    HasOneChanges,
    child_key,
    has_row,
    has_same_rows,
)

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.domain import Domain


# The entities whose children are loading, innermost last. A child built during the
# load reads its parent link from here, because the owner is not yet in its cache.
_loading_owners: ContextVar[tuple[Any, ...]] = ContextVar("_loading_owners", default=())


@contextmanager
def _loading_children_of(owner: Any) -> Iterator[None]:
    token = _loading_owners.set((*_loading_owners.get(), owner))
    try:
        yield
    finally:
        _loading_owners.reset(token)


def _repository_for(element_cls: Any) -> Any:
    """Return the repository an association loads ``element_cls`` through.

    It belongs to the domain of the open Unit of Work when that domain registers
    ``element_cls``, and to the active domain otherwise.
    """
    uow = _uow_context_stack.top
    started_in = uow._started_in if uow is not None else None
    if started_in is not None and started_in.registry._holds(element_cls):
        return started_in.repository_for(element_cls)
    return current_domain.repository_for(element_cls)


# The child and attribute an association is writing as the child's link to its
# parent. The write check for event-sourced aggregates lets this one write
# through, because the call that adds the child passes that check or is exempt
# from it.
_linking: ContextVar[tuple[Any, str] | None] = ContextVar("_linking", default=None)


def _write_link(child: Any, attribute: str, value: Any) -> None:
    """Set ``attribute`` of ``child`` to ``value`` as a link to its parent."""
    token = _linking.set((child, attribute))
    try:
        setattr(child, attribute, value)
    finally:
        _linking.reset(token)


def is_linking_child(element: Any, attribute: str) -> bool:
    """Return whether an association is writing ``attribute`` of ``element`` as its link to its parent."""
    link = _linking.get()
    return link is not None and link[0] is element and link[1] == attribute


def is_linked_now(element: Any) -> bool:
    """Return whether an association is writing the link of ``element`` to its parent."""
    link = _linking.get()
    return link is not None and link[0] is element


def _holds_identifier(value: Any) -> bool:
    # ``0`` is an identifier.
    return value is not None and value != ""


def _is_still_first(held: str, before: list[Any], after: list[Any]) -> bool:
    """Return whether ``after`` holds ``held``, with no identifier ahead of it that was not ahead in ``before``."""
    # A SQL adapter can hold a ``UUID`` where the caller passes a ``str``.
    old = [str(value) for value in before]
    new = [str(value) for value in after]
    if held not in new:
        return False
    ahead = takewhile(lambda value: value != held, new)
    return set(ahead) <= set(takewhile(lambda value: value != held, old))


class _ReferenceField(Field):
    """Hold the identifier of a ``Reference`` target as a shadow attribute."""

    def __init__(self, reference: "Reference", **kwargs: Any) -> None:
        self.reference = reference
        super().__init__(**kwargs)

    @property
    def is_extra_link(self) -> bool:
        """Return whether the field holds a link other than the reference's own attribute."""
        return self.field_name in self.reference.extra_links

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        value = self._load(value)

        if self.is_extra_link:
            # Another field of the parent reads this link. The reference's own
            # link stays as it is.
            before = self.reference.link_identifiers(instance)
            if value:
                instance.__dict__[self.field_name] = value
            else:
                instance.__dict__.pop(self.field_name, None)
            self.reference.drop_parent_if_moved(instance, before)
        elif value:
            self.reference.drop_stale_link(instance, value)
            instance.__dict__[self.field_name] = value
        else:
            self._reset_values(instance)

    @override
    def __delete__(self, instance: Any) -> None:
        if self.is_extra_link:
            before = self.reference.link_identifiers(instance)
            instance.__dict__.pop(self.field_name, None)
            self.reference.drop_parent_if_moved(instance, before)
        else:
            self._reset_values(instance)

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` without validation.

        The shadow value is stored unchecked: an identifier carries no class to
        check against the target.
        """
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        """Raise ``NotImplementedError``. A subclass must implement it."""
        raise NotImplementedError

    def _reset_values(self, instance: Any) -> None:
        self.reference.value = None
        instance.__dict__.pop(self.field_name, None)
        instance.__dict__.pop(self.reference.field_name, None)
        self.reference.delete_cached_value(instance)


class Reference(FieldCacheMixin, Field):
    """A field that refers to another entity, the reverse side of an association.

    The entity holds the referenced entity's identifier in an attribute named
    ``referenced_as`` when set, else ``<field>_<identifier field>``. The attribute is
    a shadow attribute, or a field the entity declares when the ``via`` of a
    parent's ``HasMany`` or ``HasOne`` names it.

    Assigning an unsaved entity, whose identifier is ``None``, raises ``ValueError``.
    Assigning an object that is not an instance of the resolved ``to_cls``, or
    passing one to the entity's constructor, raises ``ValidationError``.

    Args:
        to_cls: The target entity class, or its name.
        **kwargs: Options passed on to ``Field``.
    """

    #: The paired ``_ReferenceField`` clears it on reset. Nothing reads it. The
    #: declaration lets the reset path type-check.
    value: Any

    def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._to_cls = to_cls

        self.relation = _ReferenceField(self)
        #: The links to the same parent that other fields of the parent read,
        #: keyed by attribute name. Each holds the parent's identifier.
        self.extra_links: dict[str, _ReferenceField] = {}
        #: The links the child class declares as fields of its own. Each keeps
        #: its declared field, with its type, checks and column.
        self._declared_links: set[str] = set()
        #: The link that an annotated field of the parent with no ``via`` reads.
        #: A database model and a query name it by this name.
        self._annotation_link: str | None = None

    @property
    def to_cls(self) -> "str | type":
        """Return the target entity class, or its name until the domain resolves it."""
        return self._to_cls

    @override
    def get_attribute_name(self) -> str:
        return self.referenced_as or f"{self.field_name}_{self.linked_attribute}"

    def get_shadow_field(self) -> "tuple[str | None, _ReferenceField]":
        """Return the ``(attribute name, shadow field)`` pair.

        Entity initialization registers the shadow field from it.
        """
        return (self.attribute_name, self.relation)

    def link_fields(self) -> "list[tuple[str, _ReferenceField]]":
        """Return the ``(attribute name, shadow field)`` pair of each link the reference stores."""
        links = [(name, link) for name, link in self.extra_links.items()]
        if self.attribute_name is not None:
            links.insert(0, (self.attribute_name, self.relation))
        return links

    def link_key(self, link: str) -> str:
        """Return the domain name of the attribute ``link``, which a query and a database model use."""
        # With two links, the order of the parent's fields decides which one is
        # the reference's own, so each goes by its own name. The link of an
        # annotated field with no ``via`` is ``<parent>_id`` for any identifier,
        # so it does too.
        if self.extra_links or self._annotation_link or link in self._declared_links:
            return link
        return f"{self.field_name}_{self.linked_attribute}"

    def add_extra_link(self, owner_cls: type, name: str) -> None:
        """Add attribute ``name`` to ``owner_cls`` as a further link to the reference's target."""
        link = _ReferenceField(self)
        self.extra_links[name] = link
        self._bind_link(owner_cls, name, link)

    def _bind_link(self, owner_cls: Any, name: str, link: _ReferenceField) -> None:
        """Bind ``link`` to ``owner_cls`` under ``name``, keeping a field the class declares there."""
        if name in owner_cls.model_fields:
            self._declared_links.add(name)
        else:
            setattr(owner_cls, name, link)
        link.__set_name__(owner_cls, name)

    def _shadow_links(self) -> dict[str, _ReferenceField]:
        """Return the links the child class does not declare as fields, keyed by attribute name."""
        links = {self.get_attribute_name(): self.relation, **self.extra_links}
        return {
            name: link
            for name, link in links.items()
            if name not in self._declared_links
        }

    @override
    def get_cache_name(self) -> "str | None":
        return self.field_name

    @property
    def linked_attribute(self) -> str:
        """Return the name of the target entity's identifier attribute.

        ``__set_name__()`` calls it through ``get_attribute_name()`` before ``to_cls``
        resolves, and it then returns ``"id"``. The attribute name is set again once
        ``to_cls`` resolves.
        """
        if isinstance(self.to_cls, str):
            return "id"
        else:
            id_fld = id_field(self.to_cls)
            assert id_fld is not None
            assert id_fld.attribute_name is not None
            return id_fld.attribute_name

    def _resolve_to_cls(self, domain: "Domain", to_cls: type, owner_cls: type) -> None:
        assert isinstance(self.to_cls, str)

        self._to_cls = to_cls

        # The attribute name depends on the target's identifier field. The target
        # class is known only now.
        self.attribute_name = self.get_attribute_name()

        self.relation = _ReferenceField(self)
        setattr(owner_cls, self.attribute_name, self.relation)
        self.relation.__set_name__(owner_cls, self.attribute_name)

        # Remove the ``<field>_id`` attribute set before resolution. When the target's
        # identifier is named ``id``, the old and new names match, and it stays.
        old_attribute_name = "{}_{}".format(self.field_name, "id")
        if old_attribute_name != self.attribute_name and hasattr(
            owner_cls, old_attribute_name
        ):
            delattr(owner_cls, old_attribute_name)

        # The class gained an attribute, so the domain registers the updated class.
        domain._replace_element_by_class(owner_cls)

    @override
    def __get__(self, instance: Any, owner: Any) -> Any:
        if not hasattr(instance, "state_"):
            return None
        try:
            return self.get_cached_value(instance)
        except KeyError:
            identifiers = self.link_identifiers(instance)
            return self._resolve_links(instance, identifiers) if identifiers else None

    def link_identifiers(self, instance: Any) -> list[Any]:
        """Return each distinct identifier the links hold, in the order a read of the reference tries them."""
        return self._identifiers_in(instance.__dict__)

    def _identifiers_in(self, values: Mapping[str, Any]) -> list[Any]:
        identifiers: dict[str, Any] = {}
        for name in (self.get_attribute_name(), *self.extra_links):
            value = values.get(name)
            if _holds_identifier(value):
                identifiers.setdefault(str(value), value)
        return list(identifiers.values())

    def drop_parent_if_moved(self, instance: Any, before: list[Any]) -> None:
        """Drop the linked object of ``instance`` when its links moved from ``before``.

        ``before`` is what ``link_identifiers`` returned before the change. The
        object stays while a link holds its identifier and no new identifier comes
        ahead of it. The next read after a drop resolves the links again.
        """
        self._drop_unless_first(instance, before, self.link_identifiers(instance))

    def _drop_unless_first(
        self, instance: Any, before: list[Any], after: list[Any]
    ) -> None:
        parent = self.get_cached_value(instance, None)
        if parent is None or not _is_still_first(
            str(getattr(parent, _id_field_name(parent))), before, after
        ):
            self._drop_parent(instance)

    def _drop_parent(self, instance: Any) -> None:
        instance.__dict__.pop(self.field_name, None)
        self.delete_cached_value(instance)

    def _resolve_links(self, instance: Any, identifiers: list[Any]) -> Any:
        reference_obj = self._loading_owner(identifiers)
        if reference_obj is not None:
            _cache_link(self, instance, reference_obj)
            return reference_obj

        reference_obj = self._fetch_first(identifiers)
        if reference_obj:
            self._set_own_value(instance, reference_obj)
        return reference_obj

    def _fetch_first(self, identifiers: list[Any]) -> Any:
        """Return the stored target of the first of ``identifiers`` that has one.

        Raises:
            ObjectNotFoundError: No target is stored under any of them.
        """
        id_name = _id_field_name(self.to_cls)
        # A link of a field that does not hold the child can carry a value that is
        # no identifier, such as the default of the declared field.
        for id_value in identifiers[:-1]:
            try:
                return self._fetch_objects(id_name, id_value)
            except exceptions.ObjectNotFoundError:
                continue
        return self._fetch_objects(id_name, identifiers[-1])

    def _loading_owner(self, identifiers: list[Any]) -> Any:
        """Return the innermost loading owner of class ``to_cls`` with one of ``identifiers``.

        Returns ``None`` when no loading owner matches.
        """
        if isinstance(self.to_cls, str):
            return None
        # A SQL adapter can hand the child a ``UUID`` while the owner holds a ``str``.
        wanted = {str(id_value) for id_value in identifiers}
        return next(
            (
                owner
                for owner in reversed(_loading_owners.get())
                if isinstance(owner, self.to_cls)
                and str(getattr(owner, _id_field_name(owner), None)) in wanted
            ),
            None,
        )

    def _fetch_objects(self, key: str, value: Any) -> Any:
        return _repository_for(self.to_cls).find_by(**{key: value})

    @override
    def _load(self, value: Any) -> Any:
        """Return ``value`` after ``Field._load``.

        Raises:
            ValidationError: ``value`` is neither an empty value nor an instance of
                the resolved ``to_cls``. The check runs before the validators.
        """
        # A falsy object such as ``0`` is checked too. Only the field's empty values
        # skip the check.
        if (
            value not in self.empty_values
            # An unresolved ``to_cls`` is a string, and ``isinstance`` cannot take it.
            and isinstance(self.to_cls, type)
            and not isinstance(value, self.to_cls)
        ):
            raise _wrong_type_error(self.field_name, self.to_cls)

        return super()._load(value)

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        value = self._load(value)

        if value:
            id_fld = id_field(value)
            assert id_fld is not None
            assert id_fld.field_name is not None
            id_value = getattr(value, id_fld.field_name)
            if id_value is None:
                raise ValueError(
                    "Target Object must be saved before being referenced",
                    self.field_name,
                )
            else:
                # A write to a declared link drops the parent the child holds.
                self._set_relation_value(instance, id_value)
                self._set_own_value(instance, value)
        else:
            self._reset_values(instance)

    def drop_stale_link(self, instance: Any, id_value: Any) -> None:
        """Drop the linked object of ``instance`` when ``id_value`` names another one.

        The next read resolves the link from ``id_value``.
        """
        name = self.get_attribute_name()
        self.drop_link_if_changed(instance, name, instance.__dict__.get(name), id_value)

    def drop_link_if_changed(
        self, instance: Any, name: str, before: Any, after: Any
    ) -> None:
        """Drop the linked object of ``instance`` when its link ``name`` moved from ``before`` to ``after``.

        With more than one link, the object stays while a link holds its identifier
        and no new identifier comes ahead of it. The next read after a drop resolves
        the links from the stored foreign keys.
        """
        if before is None and not self.extra_links:
            return
        self._drop_unless_first(
            instance,
            self._identifiers_in({**instance.__dict__, name: before}),
            self._identifiers_in({**instance.__dict__, name: after}),
        )

    def _set_own_value(self, instance: Any, value: Any) -> None:
        if value is None:
            instance.__dict__.pop(self.field_name, None)
            self.delete_cached_value(instance)
        else:
            instance.__dict__[self.field_name] = value
            self.set_cached_value(instance, value)

        if hasattr(instance, "state_"):
            instance.state_.mark_changed()

    def _set_relation_value(self, instance: Any, value: Any) -> None:
        if self.attribute_name in self._declared_links:
            from protean.core.entity import _write_declared_link  # noqa: PLC0415

            _write_declared_link(instance, self.attribute_name, value)
        elif value is None:
            instance.__dict__.pop(self.attribute_name, None)
        else:
            instance.__dict__[self.attribute_name] = value

    @override
    def __delete__(self, instance: Any) -> None:
        self._reset_values(instance)

    def _reset_values(self, instance: Any) -> None:
        from protean.core.entity import (  # noqa: PLC0415
            _snapshot_entity,
            _undo_on_failure,
        )

        # A declared link can refuse ``None`` after another link is cleared.
        snapshots = (
            [_snapshot_entity(instance, copy_containers=False)]
            if instance._initialized and self._declared_links
            else []
        )
        with _undo_on_failure(snapshots):
            self._clear_links(instance)
            self._set_own_value(instance, None)

    def _clear_links(self, instance: Any) -> None:
        self._set_relation_value(instance, None)
        # A read would resolve the old parent from any link left in place.
        for name in self.extra_links:
            if not _holds_identifier(instance.__dict__.get(name)):
                continue
            if name in self._declared_links:
                from protean.core.entity import _write_declared_link  # noqa: PLC0415

                _write_declared_link(instance, name, None)
            else:
                instance.__dict__[name] = None

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` without validation.

        ``to_cls`` may still be a string here. ``__set__`` checks the type once the
        reference resolves.
        """
        return value

    @override
    def as_dict(self, value: Any) -> Any:
        """Raise ``NotImplementedError``."""
        raise NotImplementedError


class Association(FieldBase, FieldDescriptorMixin, FieldCacheMixin):
    """Base class for the fields that link an entity to its child entities."""

    #: The pending change of a HasOne association, as in ``HasOneChanges.change``.
    #: Callers set it before ``has_changed`` reads it.
    change: str | None

    def __init__(self, to_cls: "str | type", **kwargs: Any) -> None:
        super().__init__(**kwargs)

        self._to_cls = to_cls
        self.via: str | None = kwargs.pop("via", None)
        self.change = None

        # An association holds no data of its own, so it is never required or unique.
        self.required = False
        self.unique = False

    @property
    def to_cls(self) -> "str | type":
        """Return the target entity class, or its name until the domain resolves it."""
        return self._to_cls

    @property
    def _target_cls(self) -> "type[BaseEntity]":
        """Return the resolved target entity class.

        At registration, ``_resolve_to_cls`` replaces the ``to_cls`` name string with
        the class. Every write path runs later, on an initialized entity.
        """
        assert not isinstance(self._to_cls, str)
        return self._to_cls

    def _resolve_to_cls(self, domain: "Domain", to_cls: type, owner_cls: type) -> None:
        """Replace the target's name with its class.

        The domain calls it on registering an element named ``to_cls``.
        """
        self._to_cls = to_cls

    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` without validation.

        ``HasOne.__set__``, ``HasMany.__set__``, ``HasMany.add()`` and the child
        list check the type against ``to_cls``.
        """
        return value

    def _linked_attribute(self, owner: type) -> str:
        """Return the attribute on the target that holds the owner's identifier."""
        if self.via:
            return self.via
        # A field built from an annotation links as ``<parent>_id`` whatever the
        # parent's identifier is called. The descriptor keeps its stored name.
        if getattr(self, "_from_annotation", False):
            return underscore(owner.__name__) + "_id"

        id_fld = id_field(owner)
        assert id_fld is not None
        assert id_fld.attribute_name is not None
        return underscore(owner.__name__) + "_" + id_fld.attribute_name

    def _linked_reference(self, owner: type) -> str:
        return underscore(owner.__name__)

    @override
    def __get__(self, instance: Any, owner: Any) -> Any:
        try:
            reference_obj = self.get_cached_value(instance)
        except KeyError:
            # Items added through ``__set__`` or ``add()`` wait in ``_temp_cache``.
            # Reading them there saves a database round trip after ``add()`` clears
            # the cache.
            temp = instance._temp_cache.get(self.field_name)
            added = temp.added if isinstance(temp, HasManyChanges) else {}
            if added:
                reference_obj = list(added.values())
                self.set_cached_value(instance, reference_obj)
            else:
                # An event-sourced aggregate has no tables. Its state is in memory and
                # in the event store, so an empty cache means it has no children.
                root = getattr(instance, "_root", None) or instance
                if getattr(getattr(root, "meta_", None), "is_event_sourced", False):
                    reference_obj = [] if isinstance(self, HasMany) else None
                    self.set_cached_value(instance, reference_obj)
                else:
                    id_fld = id_field(instance)
                    assert id_fld is not None
                    assert id_fld.field_name is not None
                    id_value = getattr(instance, id_fld.field_name)
                    reference_obj = self._fetch_objects(
                        instance, self._linked_attribute(owner), id_value
                    )

                    self._set_own_value(instance, reference_obj)

        return reference_obj

    def _set_own_value(self, instance: Any, value: Any) -> None:
        instance.__dict__[self.field_name] = value
        self.set_cached_value(instance, value)

        if hasattr(instance, "state_"):
            instance.state_.mark_changed()

    @abstractmethod
    def _fetch_objects(self, instance: Any, key: str, value: Any) -> Any:
        """Return the target entities whose ``key`` attribute equals ``value``."""

    @abstractmethod
    def as_dict(self, value: Any) -> Any:
        """Return ``value`` in a JSON-compatible form."""

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        # The owner is the entity that holds the field. The root is the aggregate
        # at the top of the hierarchy.
        if value is not None:
            # Check every item before linking one, so a refused call links none.
            self.refuse_moving(instance, value)
            for item in value if isinstance(value, list) else [value]:
                item._set_root_and_owner(instance._root, instance)

    def refuse_moving(self, instance: Any, value: Any) -> None:
        """Check that no aggregate object other than that of ``instance`` holds a child in ``value``, and link nothing.

        A value of the wrong type passes, because the setter reports it.

        Raises:
            IncorrectUsageError: A child in ``value``, or a child below it, belongs
                to an aggregate object that does not hold ``instance``.
        """
        from protean.core.entity import refuse_moving_child  # noqa: PLC0415

        items = value if isinstance(value, list) else [value]
        if all(isinstance(item, self._target_cls) for item in items):
            for item in items:
                refuse_moving_child(item, instance)

    @override
    def __delete__(self, instance: Any) -> None:
        raise exceptions.NotSupportedError(
            "Object does not support the operation being performed",
            self.field_name,
        )

    @override
    def get_cache_name(self) -> "str | None":
        return self.field_name

    @property
    def has_changed(self) -> bool:
        """Return whether a change is pending."""
        return self.change is not None

    def _clone(self) -> "Association":
        """Clone the field with all its attributes."""
        return self


class HasOne(Association):
    """A field that holds at most one child entity of an aggregate.

    The field takes an object of the target entity and refuses a dict.
    Assigning ``None`` removes the child. The child's link field takes the parent's
    identity.

    The parent's ``_temp_cache`` records the change as ``ADDED``, ``UPDATED`` or
    ``DELETED``. The repository reads this record to decide what to persist. Replacing or
    removing a stored child also records that child for deletion. The save keeps the
    child's row when another field of the same parent holds the child. It also keeps
    the row when the save has stored the child under another parent in the same
    aggregate, and the child no longer holds its link to this parent. A later
    replacement leaves the recorded child in place.
    A new object that carries the stored child's identity replaces the stored child
    and the entities enclosed in it, also when ``None`` is assigned in between.
    Assigning a stored, unchanged child back to a stored parent records no change for
    the child and marks the parent changed. A new parent records a change for it, so
    the save stores it.
    Assigning an unsaved child back keeps its pending ``ADDED``.

    The save that deletes a removed child also deletes the entities stored under
    it. The aggregate checks its invariants after the assignment. A shallow copy of
    an entity that has joined an aggregate checks its own invariants. Any other
    parent that has never joined an aggregate checks only the rules of its child
    fields. Inside an ``@apply`` method of an event-sourced aggregate, an assigned
    child takes the event's time in its unset ``on="create"`` fields, and in its
    ``on="save"`` fields unless the method assigned them in this run.

    Args:
        to_cls: The target entity class, or its name.
        **kwargs: ``description``, ``referenced_as``, and ``via``: the attribute on
            the target entity that holds the parent's identifier, in place of
            ``<parent>_<identifier>``.

    Raises:
        IncorrectUsageError: An assigned child, or a child below it, belongs to an
            aggregate object that does not hold the parent.
        ValidationError: An assigned value is not an instance of the target entity.
    """

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        if value is not None:
            _check_item_types(self, [value])

        super().__set__(instance, value)

        if value is not None:
            _link_has_one_child(self, instance, value)
            value._stamp_added()

        # A new parent has no stored child. The read below would load the child of a
        # stored parent that has the same identity.
        if instance.state_.is_new and not self.is_cached(instance):
            self.set_cached_value(instance, None)
        assert self.field_name is not None
        current_value = getattr(instance, self.field_name)
        if current_value is not None and current_value is not value:
            _unlink_from_shared_child(self, instance, current_value)
        cache = instance._temp_cache.setdefault(self.field_name, HasOneChanges())
        _record_has_one_change(instance, cache, current_value, value)

        self._set_own_value(instance, value)

        _postcheck_root(instance)

    @override
    def _fetch_objects(self, instance: Any, key: str, value: Any) -> Any:
        try:
            repo = _repository_for(self.to_cls)
            with _loading_children_of(instance):
                obj = repo._dao.find_by(**{repo._dao.query_names.key_of(key): value})

            # Writing to ``__dict__`` skips ``__setattr__``, which would call
            # ``mark_changed()`` and make a child just loaded with this value look changed.
            obj.__dict__[key] = value
            _link_loaded_child(self, instance, obj, key)

            return obj
        except exceptions.ObjectNotFoundError:
            return None

    @override
    def as_dict(self, value: Any) -> Any:
        if value is not None:
            return value.to_dict()


class _ChildList(list[Any]):
    """The list of child entities that a ``HasMany`` field returns.

    ``append``, ``extend``, ``+=``, ``remove``, ``pop``, ``clear`` and ``del``
    record each added and removed child on the parent, link an added child to it
    and run the aggregate's invariants. On a shallow copy of an entity that has
    joined an aggregate, they run the invariants of the copy. Any other parent that
    has never joined an aggregate checks only the rules of its child fields. A call
    that raises leaves the list, the record and the children as they were.
    ``remove`` finds a child by its identity.

    Raises:
        IncorrectUsageError: An added child is in the list, or another object
            with its identity is, or a call adds one identity twice. An added
            child, or a child below it, belongs to an aggregate object that does
            not hold the parent. The parent is in an event-sourced aggregate, and
            no ``@apply`` method runs.
        IndexError: ``pop`` or ``del`` takes an index that the list does not have.
        NotSupportedError: A call places, repeats or reorders children.
        ValidationError: An added item is not an instance of the target entity,
            the field is frozen, or a rule or an invariant fails.
        ValueError: ``remove`` takes a child that is not in the list.
    """

    __slots__ = ("_field", "_owner")

    def __init__(self, owner: Any, field: "HasMany", items: Iterable[Any]) -> None:
        super().__init__(items)
        self._owner = owner
        self._field = field

    @override
    def __reduce_ex__(self, protocol: SupportsIndex) -> Any:
        return (list, (list(self),))

    def __copy__(self) -> list[Any]:
        return list(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> list[Any]:
        copied: list[Any] = []
        # Each child refers back to the parent that holds this list.
        memo[id(self)] = copied
        copied.extend(copy.deepcopy(item, memo) for item in self)
        return copied

    @override
    def append(self, item: Any) -> None:
        self._add([item])

    @override
    def extend(self, items: Iterable[Any]) -> None:
        self._add(list(items))

    @override
    def __iadd__(self, items: Iterable[Any]) -> Self:
        self._add(list(items))
        return self

    @override
    def remove(self, item: Any) -> None:
        self._open()

        def without(children: list[Any]) -> list[Any]:
            # ``list.remove`` compares with ``==``, which a child class can redefine.
            if isinstance(item, self._field._target_cls):
                key = child_key(item)
                for index, child in enumerate(children):
                    if child_key(child) == key:
                        del children[index]
                        return children
            raise ValueError(f"{item!r} is not in {self._name()}")

        _replace_children(self._field, self._owner, self, without)

    @override
    def pop(self, index: SupportsIndex = -1) -> Any:
        self._open()
        position = operator.index(index)
        popped: Any = None

        def without(children: list[Any]) -> list[Any]:
            nonlocal popped
            popped = children.pop(position)
            return children

        _replace_children(self._field, self._owner, self, without)
        return popped

    @override
    def clear(self) -> None:
        del self[:]

    @override
    def __delitem__(self, index: SupportsIndex | slice) -> None:
        self._open()
        position = _read_index(index)

        def without(children: list[Any]) -> list[Any]:
            del children[position]
            return children

        if len(without(list(self))) != len(self):
            _replace_children(self._field, self._owner, self, without)

    @override
    def insert(self, index: SupportsIndex, item: Any) -> NoReturn:
        self._refuse_placing()

    @override
    def __setitem__(self, index: Any, value: Any) -> NoReturn:
        self._refuse_placing()

    @override
    def sort(self, *, key: Any = None, reverse: bool = False) -> NoReturn:
        self._refuse_ordering()

    @override
    def reverse(self) -> NoReturn:
        self._refuse_ordering()

    @override
    def __imul__(self, count: SupportsIndex) -> NoReturn:
        raise exceptions.NotSupportedError(
            f"{self._name()} cannot repeat its children, because a child sits in "
            f"the list once. Add new children with `extend`."
        )

    def _name(self) -> str:
        return f"`{type(self._owner).__name__}.{self._field.field_name}`"

    def _refuse_placing(self) -> NoReturn:
        raise exceptions.NotSupportedError(
            f"{self._name()} cannot place a child at a position, because stored "
            f"children keep no order. Add the child with `append`."
        )

    def _refuse_ordering(self) -> NoReturn:
        raise exceptions.NotSupportedError(
            f"{self._name()} cannot be reordered, because stored children keep no "
            f"order. Read the children in order with "
            f"`sorted({underscore(type(self._owner).__name__)}."
            f"{self._field.field_name}, key=...)`."
        )

    def _open(self) -> None:
        """Raise when the parent refuses a change to the field, and make this the list the field holds."""
        assert self._field.field_name is not None
        self._owner._refuse_child_change(self._field.field_name)
        held = getattr(self._owner, self._field.field_name)
        # An undo drops a list that was first read inside the undone block, and
        # the next read builds another one.
        if held is not self:
            list.__setitem__(self, slice(None), held)
            _hold(self._field, self._owner, self)

    def _add(self, items: list[Any]) -> None:
        self._open()
        if not items:
            return
        _check_item_types(self._field, items)
        _refuse_duplicates(self._field, self._owner, items)

        def with_items(children: list[Any]) -> list[Any]:
            _refuse_held_identities(self._field, self._owner, children, items)
            for item in items:
                if any(child is item for child in children):
                    raise exceptions.IncorrectUsageError(
                        f"The {_describe_child(item)} is already in {self._name()}."
                    )
            return [*children, *items]

        _replace_children(self._field, self._owner, self, with_items)


class HasMany(Association):
    """A field that holds the many child entities of an aggregate.

    Reading the field returns a list that records its changes. ``append``,
    ``extend``, ``+=``, ``remove``, ``pop``, ``clear`` and ``del`` add and remove
    children. The calls that place or reorder a child raise ``NotSupportedError``.

    Assigning a list, as in ``order.items = [item1, item2]``, replaces the
    children. It adds each new child, removes each child missing from the list
    and leaves a child that is in both alone. Each item is an object of the target
    entity, and the field refuses a dict. Assigning the field the list it holds
    changes nothing.

    Args:
        to_cls: The target entity class, or its name.
        **kwargs: ``description``, ``referenced_as``, and ``via``: the attribute on
            the target entity that holds the parent's identifier, in place of
            ``<parent>_<identifier>``.

    Raises:
        IncorrectUsageError: An assigned list holds one identity twice, or holds
            another object with the identity of a current child. An assigned
            child, or a child below it, belongs to an aggregate object that does
            not hold the parent. The parent is in an event-sourced aggregate, and
            no ``@apply`` method runs.
        ValidationError: An assigned item is not an instance of the target entity,
            the field is frozen, or a rule or an invariant fails.
    """

    @override
    def __get__(self, instance: Any, owner: Any) -> Any:
        value = super().__get__(instance, owner)
        # The state of a shallow copy still holds the list of its source.
        if isinstance(value, _ChildList) and value._owner is instance:
            return value
        if isinstance(value, list):
            value = _ChildList(instance, self, value)
            _hold(self, instance, value)
        return value

    @override
    def __set__(self, instance: Any, value: Any) -> None:
        # A copy, because the caller can pass the list this call changes.
        values = list(value) if isinstance(value, list) else [value]
        _check_item_types(self, values)

        # A new parent has no stored children, so the read below needs no query.
        if instance.state_.is_new and not self.is_cached(instance):
            self.set_cached_value(instance, [])
        assert self.field_name is not None
        held = getattr(instance, self.field_name)

        # The rules of an annotated field report a child given twice to the
        # constructor, with the parent's other errors. A field declared with
        # ``HasMany`` has no rules. Its constructor accepts an unsaved child twice,
        # and keeps the last object given for a stored one.
        if instance._initialized:
            _refuse_duplicates(self, instance, values)
        else:
            values = _last_of(values, _stored_keys(self, values))

        def replaced(children: list[Any]) -> list[Any]:
            _refuse_held_identities(self, instance, children, values)
            return values

        _replace_children(self, instance, held, replaced, assigned=values)

    def add(self, instance: Any, items: Any) -> None:
        """Add one or more child entities to the parent.

        Available on the parent as `add_<field name>`.

        The parent's ``_temp_cache`` records an entity whose identity is not yet
        linked as added, unless the add cancels a removal. It records an entity
        that cancels a removal, and a linked entity that is persisted and changed,
        as updated. When that linked entity is still recorded as added, the added
        record takes the new object too. The repository reads this record to decide
        what to persist.

        A new parent can have the identity of a stored parent. When its constructor
        did not set the field, the first read of the field loads the entities stored
        under that identity. An entity given under the identity of a loaded one
        takes its place, and the record holds it as updated when it is stored and as
        added when it is new.

        When the field holds no entity with the identity of a removed one, adding
        the removed object back before the save cancels its removal. The entity then
        keeps its row and the entities enclosed in it. A stored copy that no
        aggregate holds, such as one read through the entity's own repository,
        cancels the removal when the same entities are stored under both. Any other
        entity with that identity replaces the removed one, and the removal stays
        pending.
        When one call gives the identity of a removed entity twice, the field holds
        only the last entity given. A field declared with ``HasMany`` does the same
        for a stored entity that it does not hold yet.

        Each child's link field takes the parent's identity. An empty list removes
        every current child. The aggregate checks its invariants before and after
        the change. A shallow copy of an entity that has joined an aggregate checks
        its own invariants at the same two points. Any other parent that has never
        joined an aggregate checks only the rules of its child fields, after the
        change. Inside an ``@apply`` method of an event-sourced aggregate, each
        added child takes the event's time in its unset ``on="create"`` fields, and
        in its ``on="save"`` fields unless the method assigned them in this run.

        Args:
            instance: The parent entity.
            items: The child entity or entities to add.

        Raises:
            IncorrectUsageError: An item, or a child below it, belongs to an
                aggregate object that does not hold the parent. No item is linked.
            ValidationError: An item is not an instance of the target entity.
        """
        # A copy, because the caller can pass the list this call changes.
        items = list(items) if isinstance(items, list) else [items]
        _check_item_types(self, items)

        super().__set__(instance, items)
        _precheck_root(instance)

        assert self.field_name is not None
        data = getattr(instance, self.field_name)

        instance_id_name = _id_field_name(instance)

        current_keys = [child_key(value) for value in data]

        if len(items) == 0 and len(current_keys) > 0:
            self.remove(instance, data)

        cache = instance._temp_cache.setdefault(self.field_name, HasManyChanges())
        cache.rekey()
        given_once = cache.removed.keys() | _stored_keys(self, items)
        for item in _last_of(items, given_once - set(current_keys)):
            key = child_key(item)
            if key not in current_keys:
                if _cancels_removal(cache, item):
                    _link_added(self, instance, item)
                else:
                    _record_added(self, instance, cache, item)
                list.append(data, item)
            elif instance.state_.is_new and key not in cache.added:
                _record_over_loaded(self, instance, cache, item)
                _replace_by_identity(data, item)
            elif item.state_.is_persisted and item.state_.is_changed:
                _link_has_many_child(self, instance, item, instance_id_name)
                _record_updated(cache, item)
                _replace_by_identity(data, item)

        _postcheck_root(instance)

    def remove(self, instance: Any, items: Any) -> None:
        """Remove one or more child entities from the parent.

        Available on the parent as ``remove_<field name>``. The parent's
        ``_temp_cache`` records each removed child that was stored, and forgets an
        added child that was never stored. The save that deletes a removed
        child also deletes the entities stored under it. The aggregate checks its
        invariants before and after the change. A shallow copy of an entity that has
        joined an aggregate checks its own invariants at the same two points. Any
        other parent that has never joined an aggregate checks only the rules of its
        child fields, after the change.

        Args:
            instance: The parent entity.
            items: The child entity or entities to remove.

        Raises:
            ValidationError: An item is not an instance of the target entity.
        """
        _precheck_root(instance)

        assert self.field_name is not None
        data = getattr(instance, self.field_name)
        # A copy, because the caller can pass the list this call changes.
        items = list(items) if isinstance(items, list) else [items]
        _check_item_types(self, items)

        # The caller can pass another object with the identity of a held child. The
        # save needs the held one, which knows the entities stored under it.
        current_keys = {child_key(value): value for value in data}
        items = [current_keys.get(child_key(item), item) for item in items]

        cache = instance._temp_cache.setdefault(self.field_name, HasManyChanges())
        cache.rekey()
        removed_keys: set[Any] = set()
        for item in items:
            key = child_key(item)
            # A child passed twice is still in ``current_keys`` the second
            # time, so it would get a delete it may not need.
            if key in removed_keys:
                continue
            if key in cache.added or (key in current_keys and key not in cache.removed):
                _record_removed(cache, item)
                removed_keys.add(key)

        for item in items:
            if child_key(item) in removed_keys:
                _unlink_from_shared_child(self, instance, item)

        if removed_keys:
            children = [item for item in data if child_key(item) not in removed_keys]
            list.__setitem__(data, slice(None), children)

        _postcheck_root(instance)

    @override
    def _fetch_objects(self, instance: Any, key: str, value: Any) -> list[Any]:
        """Return the stored children with the pending ``_temp_cache`` changes applied."""
        dao = _repository_for(self._target_cls)._dao
        with _loading_children_of(instance):
            data = dao.query.filter(**{dao.query_names.key_of(key): value}).all().items

        # Writing to ``__dict__`` skips ``__setattr__``, which would call
        # ``mark_changed()`` and make a child just loaded with this value look changed.
        for item in data:
            item.__dict__[key] = value
            _link_loaded_child(self, instance, item, key)

        cache = instance._temp_cache.get(self.field_name)
        if cache is None:
            cache = HasManyChanges()

        for item in cache.added.values():
            data.append(item)

        removed_keys = {child_key(item) for item in cache.removed.values()}
        return [
            cache.updated.get(child_key(obj), obj)
            for obj in data
            if child_key(obj) not in removed_keys
        ]

    @override
    def as_dict(self, value: Any) -> list[Any]:
        return [item.to_dict() for item in value]

    def get(self, instance: Any, **kwargs: Any) -> Any:
        """Return the one child whose attributes equal ``kwargs``.

        Available on the parent as ``get_one_from_<field name>``.

        Args:
            instance: The parent entity.
            **kwargs: The attribute values to match.

        Raises:
            ObjectNotFoundError: No child matches.
            TooManyObjectsError: More than one child matches.
        """
        data = self.filter(instance, **kwargs)

        if len(data) == 0:
            raise exceptions.ObjectNotFoundError(
                "No linked entities matching criteria found"
            )

        if len(data) > 1:
            raise exceptions.TooManyObjectsError(
                "Multiple linked entities matching criteria found"
            )

        return data[0]

    def filter(self, instance: Any, **kwargs: Any) -> list[Any]:
        """Return the children whose attributes equal ``kwargs``.

        Available on the parent as ``filter_<field name>``. For a collection
        field that converts its datetimes to UTC, each ``datetime`` in the value
        to match is converted the same way.

        Args:
            instance: The parent entity.
            **kwargs: The attribute values to match.

        Raises:
            ValidationError: A ``datetime`` in the value of such a field is out
                of range in UTC.
        """
        # ``utc_datetime`` imports ``spec``, which imports this module.
        from .utc_datetime import utc_collection_value  # noqa: PLC0415

        assert self.field_name is not None
        child_fields = fields(self._target_cls)
        kwargs = {
            key: utc_collection_value(child_fields.get(key), key, value)
            for key, value in kwargs.items()
        }
        data = getattr(instance, self.field_name)
        return [
            item
            for item in data
            if all(getattr(item, key) == value for key, value in kwargs.items())
        ]


# A subclass could override a private name on an association field. The helpers
# below are module functions for that reason.
def _precheck_root(instance: Any) -> None:
    from protean.core.entity import check_before  # noqa: PLC0415

    if instance._initialized:
        check_before(instance._root if instance._root is not None else instance)


def _postcheck_root(instance: Any) -> None:
    from protean.core.entity import check_after  # noqa: PLC0415

    if instance._initialized:
        check_after(instance._root if instance._root is not None else instance)


def _wrong_type_error(field_name: "str | None", cls: type) -> ValidationError:
    return ValidationError(
        {
            "_entity": [
                f"Value assigned to '{field_name}' is not of type '{cls.__name__}'"
            ]
        }
    )


def _check_item_types(field: Association, items: list[Any]) -> None:
    for item in items:
        if isinstance(item, dict):
            assert field.field_name is not None
            raise ValidationError(
                {field.field_name: [dict_refusal_message(field._target_cls, item)]}
            )
        if not isinstance(item, field._target_cls):
            raise _wrong_type_error(field.field_name, field._target_cls)


def check_assigned_type(field: Association, value: Any) -> None:
    """Check that ``value`` holds built objects of the class ``field`` names, and link nothing.

    ``HasOne`` also accepts ``None``, and ``HasMany`` a list of objects.

    Raises:
        ValidationError: ``value``, or an item of a ``HasMany`` list, is not an
            object of that class. A dict is refused too.
    """
    if isinstance(field, HasMany):
        items = value if isinstance(value, list) else [value]
    else:
        items = [] if value is None else [value]
    _check_item_types(field, items)


def _hold(field: HasMany, instance: Any, children: _ChildList) -> None:
    # The undo of a failed change relies on the two places holding one list.
    instance.__dict__[field.field_name] = children
    field.set_cached_value(instance, children)


def _read_index(index: SupportsIndex | slice) -> int | slice:
    """Return ``index`` as plain integers, calling each ``__index__`` once."""
    if isinstance(index, slice):
        return slice(
            *(
                None if part is None else operator.index(part)
                for part in (index.start, index.stop, index.step)
            )
        )
    return operator.index(index)


def _describe_child(child: Any) -> str:
    identity = _identity_or_none(child)
    name = f"`{type(child).__name__}`"
    return f"{name} `{identity}`" if identity is not None else f"unsaved {name}"


def _refuse_duplicates(field: HasMany, instance: Any, items: list[Any]) -> None:
    """Raise ``IncorrectUsageError`` when ``items`` holds one identity twice."""
    seen: set[Any] = set()
    for item in items:
        key = child_key(item)
        if key in seen:
            raise exceptions.IncorrectUsageError(
                f"The {_describe_child(item)} is given twice to "
                f"`{type(instance).__name__}.{field.field_name}`. A child sits in "
                f"the list once."
            )
        seen.add(key)


def _refuse_held_identities(
    field: HasMany, instance: Any, held: list[Any], items: list[Any]
) -> None:
    """Raise ``IncorrectUsageError`` when an item is another object with the identity of a child in ``held``."""
    held_by_key = {child_key(child): child for child in held}
    for item in items:
        current = held_by_key.get(child_key(item), item)
        if current is not item:
            raise exceptions.IncorrectUsageError(
                f"`{type(instance).__name__}.{field.field_name}` already holds the "
                f"{_describe_child(item)} as another object. Change that child in "
                f"place, where Protean checks its status transitions."
            )


def _replace_children(
    field: HasMany,
    instance: Any,
    held: _ChildList,
    edit: Callable[[list[Any]], list[Any]],
    assigned: Iterable[Any] = (),
) -> None:
    """Make ``held`` hold what ``edit`` returns, as one change of ``instance``.

    ``edit`` takes a copy of the children in ``held``. Records and links each
    child that ``held`` gains, and records each child it loses. Links each child
    in ``assigned`` that another parent owns to ``instance``, which raises when the
    child belongs to another aggregate object. The aggregate runs its invariants once
    before and once after. A shallow copy of an entity that has joined an aggregate
    runs its own invariants at the same two points. Any other ``instance`` that has
    never joined an aggregate checks only the rules of its child fields, after the
    change.
    """

    def plan() -> tuple[list[Any], Callable[[], None]]:
        children = edit(list(held))
        before = {child_key(child): child for child in held}
        after = {child_key(child) for child in children}
        added = [child for child in children if child_key(child) not in before]
        removed = [child for key, child in before.items() if key not in after]
        # A shallow copy of an aggregate holds children that belong to its source,
        # and linking one of them raises.
        moved = [
            child
            for child in assigned
            if child_key(child) in before and child._owner is not instance
        ]
        # An open block restores each child it has a snapshot of. The caller takes the
        # snapshots after this call, so a refused child must raise here.
        field.refuse_moving(instance, [*added, *moved])

        def change() -> None:
            Association.__set__(field, instance, [*added, *moved])
            cache = instance._temp_cache.setdefault(field.field_name, HasManyChanges())
            cache.rekey()
            for child in removed:
                _record_removed(cache, child)
                _unlink_from_shared_child(field, instance, child)
            for child in added:
                if _cancels_removal(cache, child):
                    _link_added(field, instance, child)
                else:
                    _record_added(field, instance, cache, child)
            if instance.state_.is_new:
                _record_loaded(cache, assigned)
            list.__setitem__(held, slice(None), children)

        return [*added, *moved, *removed], change

    instance._change_children(field, plan)


def _stored_keys(field: HasMany, items: list[Any]) -> set[Any]:
    """Return the key of each stored item, or no key when ``field`` has child rules."""
    from protean.fields.child import child_rules  # noqa: PLC0415

    # The rules of an annotated field report a child given twice, so it must stay
    # in the list for them to find.
    if child_rules(field) is not None:
        return set()
    return {child_key(item) for item in items if item.state_.is_persisted}


def _last_of(items: list[Any], keys: set[Any]) -> list[Any]:
    """Return ``items`` with only the last one for each identity in ``keys``."""
    last = {child_key(item): index for index, item in enumerate(items)}
    return [
        item
        for index, item in enumerate(items)
        if (key := child_key(item)) not in keys or last[key] == index
    ]


def _cancels_removal(cache: HasManyChanges, child: Any) -> bool:
    """Forget the pending delete of a stored ``child``, and return whether it did.

    The child then counts as updated, so a later read of the field returns this
    object and its edits.

    The delete stays when ``child`` or the removed object has no row. It also
    stays when ``child`` is a copy and a field it has loaded shows other stored
    entities than the same field of the removed object. A field that the copy has
    not loaded is not compared.
    """
    removed = cache.removed.get(child_key(child))
    if (
        removed is None
        or not has_row(child)
        or not has_row(removed)
        or not has_same_rows(child, removed)
    ):
        return False
    del cache.removed[child_key(child)]
    cache.updated[child_key(child)] = child
    if child is not removed:
        # The row can hold other values than the copy.
        child.state_.mark_changed()
    return True


def _record_added(
    field: HasMany, instance: Any, cache: HasManyChanges, item: Any
) -> None:
    # When one item is added twice, the cache keeps the last one.
    cache.added[child_key(item)] = item
    _link_added(field, instance, item)


def _record_over_loaded(
    field: HasMany, instance: Any, cache: HasManyChanges, item: Any
) -> None:
    # The new parent holds a child with this identity that it loaded, or that the
    # caller gave before. The record tells the save that the caller gave ``item``.
    key = child_key(item)
    if has_row(item):
        _link_has_many_child(field, instance, item, _id_field_name(instance))
        cache.updated[key] = item
    else:
        cache.updated.pop(key, None)
        _record_added(field, instance, cache, item)


def _record_updated(cache: HasManyChanges, item: Any) -> None:
    """Record a changed ``item`` as updated.

    ``item`` also replaces the object with its identity in ``cache.added``, if there is one.
    """
    key = child_key(item)
    cache.updated[key] = item
    if key in cache.added:
        # The save writes the object in ``added``, so it must be the one the field
        # holds.
        cache.added[key] = item


def _record_loaded(cache: HasManyChanges, items: Iterable[Any]) -> None:
    # The record tells the save that the caller gave these children. When a ``HasOne``
    # holds the new parent, the save drops a loaded child that has no record.
    for item in items:
        if has_row(item) and child_key(item) not in cache.added:
            cache.updated[child_key(item)] = item


def _link_added(field: HasMany, instance: Any, item: Any) -> None:
    _link_has_many_child(field, instance, item, _id_field_name(instance))
    item._stamp_added()


def _record_removed(cache: HasManyChanges, item: Any) -> None:
    key = child_key(item)
    # ``given_children`` would return a removed child that stays in ``updated``.
    cache.updated.pop(key, None)
    added_item = cache.added.pop(key, None)
    if added_item is None:
        cache.removed.setdefault(key, item)
    elif added_item.state_.is_persisted:
        # Only a stored child needs a delete.
        cache.removed[key] = added_item


def _id_field_name(entity_or_cls: Any) -> str:
    id_fld = id_field(entity_or_cls)
    assert id_fld is not None
    assert id_fld.field_name is not None
    return id_fld.field_name


def _identity_or_none(entity: Any) -> Any:
    """Return the entity's identity, or None when ``entity`` is None."""
    if entity is None:
        return None
    return getattr(entity, _id_field_name(entity))


def _link_has_one_child(field: HasOne, instance: Any, value: Any) -> None:
    id_value = getattr(instance, _id_field_name(instance))
    linked_attribute = field._linked_attribute(instance.__class__)
    # Each write marks a stored child changed, so a write of an equal value would make
    # the save store an unchanged child again.
    if (
        hasattr(value, linked_attribute)
        and getattr(value, linked_attribute) != id_value
    ):
        _write_link(value, linked_attribute, id_value)  # Replaces any link on purpose.
    _clear_other_links(field, instance, value)

    # The link from the child to the parent object is temporary. It changes nothing
    # the save stores, so a stored child that was unchanged stays unchanged.
    linked_reference = field._linked_reference(type(instance))
    if value.__dict__.get(linked_reference) is not instance:
        unchanged = value.state_.is_persisted and not value.state_.is_changed
        _link_parent_object(field, instance, value)
        if unchanged:
            value.state_.mark_retrieved()


def _stored_old_child(cache: HasOneChanges, current_value: Any) -> Any:
    # A child that was never stored has no row for the save to delete, so ``old_value``
    # holds only a stored child.
    if cache.old_value is not None:
        return cache.old_value
    if current_value is not None and current_value.state_.is_persisted:
        return current_value
    return None


def _record_has_one_change(
    instance: Any, cache: HasOneChanges, current_value: Any, value: Any
) -> None:
    stored_old = _stored_old_child(cache, current_value)
    value_id = _identity_or_none(value)
    if value is None:
        cache.change = "DELETED" if stored_old is not None else None
        cache.old_value = stored_old
    elif (
        stored_old is not None
        and _identity_or_none(stored_old) == value_id
        and has_row(value)
    ):
        # The stored child is assigned back, so it stays stored. When a ``HasOne``
        # holds the new parent, the save drops a loaded child that has no record.
        recorded = value.state_.is_changed or instance.state_.is_new
        cache.change = "UPDATED" if recorded else None
        cache.old_value = None
    elif stored_old is not None:
        cache.change = "UPDATED"
        cache.old_value = stored_old
    elif value is not current_value:
        # A child that was never stored and is assigned back skips this branch. It
        # keeps its pending change, or the save would drop it. The check compares
        # objects, because an unsaved child's identity can be None.
        cache.change = "ADDED"


def _link_has_many_child(
    field: HasMany, instance: Any, item: Any, instance_id_name: str
) -> None:
    _write_link(
        item,
        field._linked_attribute(type(instance)),
        getattr(instance, instance_id_name),
    )

    _clear_other_links(field, instance, item)
    # The link from the child to the parent object is temporary.
    _link_parent_object(field, instance, item)


def _link_parent_object(field: Association, instance: Any, child: Any) -> None:
    linked_reference = field._linked_reference(type(instance))
    reference = fields(child).get(linked_reference)
    link = field._linked_attribute(type(instance))
    if isinstance(reference, Reference) and (
        getattr(field, "_from_annotation", False)
        or link in reference.extra_links
        or link in reference._declared_links
    ):
        # The child already holds the link. Assigning the parent through the
        # ``Reference`` writes the reference's own link, which belongs to another
        # field of the parent when the child sits in two of them.
        _cache_link(reference, child, instance)
    else:
        _write_link(child, linked_reference, instance)


def _unlink_from_shared_child(field: Association, instance: Any, child: Any) -> None:
    """Clear the link of ``field`` on a removed ``child`` that another field of the parent can hold.

    A link that the child declares as a field stays when that field is frozen or
    takes no ``None``.
    """
    reference = fields(child).get(field._linked_reference(type(instance)))
    if not isinstance(reference, Reference) or not reference.extra_links:
        return
    # Moved to another field, the child would otherwise keep this link and
    # load in both fields.
    _clear_link(child, field._linked_attribute(type(instance)))


def _clear_other_links(field: Association, instance: Any, child: Any) -> None:
    """Clear each link of an added ``child`` that no field of ``instance`` holds it through.

    A child built with its parent object, or taken from another parent, can hold
    the link of a field it is not in. A link that the child declares as a field
    stays when that field is frozen or takes no ``None``.
    """
    owner = type(instance)
    reference = fields(child).get(field._linked_reference(owner))
    if not isinstance(reference, Reference) or not reference.extra_links:
        return
    others = cast("Iterable[Association]", association_fields(instance).values())
    kept = {
        other._linked_attribute(owner)
        for other in others
        if other is field or _shares_child(other, field, instance, child)
    }
    for link, _ in reference.link_fields():
        if link not in kept and _holds_identifier(child.__dict__.get(link)):
            _clear_link(child, link)


def _shares_child(
    other: Association, field: Association, instance: Any, child: Any
) -> bool:
    """Return whether ``other`` is loaded and holds the ``child`` that ``field`` gets.

    Another object with the identity of ``child`` counts only when both fields
    hold the same entity type.
    """
    held = other.get_cached_value(instance, None)
    children = held if isinstance(held, list) else [held]
    # A child is stored in the table of its field's type, and an identity is
    # unique only within one table.
    same_table = other._target_cls is field._target_cls
    return any(
        item is child or (same_table and child_key(item) == child_key(child))
        for item in children
        if item is not None
    )


def _clear_link(child: Any, link: str) -> None:
    if link in type(child).model_fields:
        from protean.core.entity import _clear_declared_link  # noqa: PLC0415

        _clear_declared_link(child, link)
    else:
        _write_link(child, link, None)


def _link_loaded_child(field: Association, instance: Any, child: Any, key: str) -> None:
    """Link a child just loaded under ``instance`` to that object, leaving it unchanged.

    ``key`` is the child's attribute that holds the identifier of ``instance``.
    """
    references = [
        link
        for link in fields(child).values()
        if isinstance(link, Reference) and link.to_cls is type(instance)
    ]
    # A ``via`` attribute that is no Reference's own link, such as an extra link,
    # falls back to the Reference that adding the child links.
    conventional = field._linked_reference(type(instance))
    reference = next(
        (link for link in references if link.get_attribute_name() == key),
        next((link for link in references if link.field_name == conventional), None),
    )
    if reference is not None:
        _cache_link(reference, child, instance)


def _cache_link(reference: Reference, child: Any, parent: Any) -> None:
    # Unlike ``Reference._set_own_value``, this skips ``mark_changed()``. The child
    # already holds the parent's identifier, so the link changes nothing a save writes.
    assert reference.field_name is not None
    child.__dict__[reference.field_name] = parent
    reference.set_cached_value(child, parent)


def _replace_by_identity(entities: list[Any], item: Any) -> None:
    for i, existing in enumerate(entities):
        if child_key(existing) == child_key(item):
            # The child list refuses an assignment to an index.
            list.__setitem__(entities, i, item)
            break
