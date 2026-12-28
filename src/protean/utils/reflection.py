"""Read the fields of a domain element class or instance."""

from __future__ import annotations

import contextlib
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from protean.exceptions import IncorrectUsageError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from protean.fields.base import Field
    from protean.utils.container import Element

_FIELDS = "__container_fields__"
_ID_FIELD_NAME = "__container_id_field_name__"

_ignores_failed_methods: ContextVar[bool] = ContextVar(
    "ignores_failed_methods", default=False
)


def fields(class_or_instance: type[Element] | Element) -> dict[str, Field]:
    """Return the fields of the element, keyed by name.

    Raises:
        IncorrectUsageError: When the element has no fields.
    """
    try:
        fields_dict: dict[str, Field] = getattr(class_or_instance, _FIELDS)
    except AttributeError as e:
        raise IncorrectUsageError(f"{class_or_instance} does not have fields") from e

    return fields_dict


def data_fields(class_or_instance: type[Element] | Element) -> dict[str, Field]:
    """Return the fields of the element without the internal ``_metadata`` field.

    Raises:
        IncorrectUsageError: When the element has no fields.
    """
    try:
        fields_dict = dict(getattr(class_or_instance, _FIELDS))
        fields_dict.pop("_metadata", None)
    except AttributeError as e:
        raise IncorrectUsageError(f"{class_or_instance} does not have fields") from e

    return fields_dict


def id_field(class_or_instance: type[Element] | Element) -> Field | None:
    """Return the identity field of the element, or None when it has none."""
    try:
        field_name = getattr(class_or_instance, _ID_FIELD_NAME)
    except AttributeError:
        return None

    return fields(class_or_instance)[field_name]


def has_id_field(class_or_instance: type[Element] | Element) -> bool:
    """Return whether the element has an identity field."""
    return hasattr(class_or_instance, _ID_FIELD_NAME)


def has_fields(class_or_instance: type[Element] | Element) -> bool:
    """Return whether the element has fields."""
    return hasattr(class_or_instance, _FIELDS)


def attributes(class_or_instance: type[Element] | Element) -> dict[str, Field]:
    """Return the stored attributes of the element, keyed by attribute name.

    Raises:
        IncorrectUsageError: When the element has no fields.
    """
    attributes_dict: dict[str, Field] = {}

    for field_obj in fields(class_or_instance).values():
        attributes_dict.update(_field_attributes(field_obj))

    return attributes_dict


def _field_attributes(field_obj: Field) -> dict[str, Field]:
    """Return the attributes that *field_obj* stores, keyed by attribute name."""
    from protean.fields.association import Association, Reference  # noqa: PLC0415
    from protean.fields.embedded import (  # noqa: PLC0415
        ValueObject,
        embedded_value_object_cls,
        stored_columns,
    )

    if isinstance(field_obj, ValueObject) or embedded_value_object_cls(field_obj):
        return {
            column.attribute_name: column
            for column in stored_columns(field_obj).values()
            if column.attribute_name is not None
        }
    if isinstance(field_obj, Reference):
        # A link the element declares as a field comes from that field.
        return dict(field_obj._shadow_links())
    if isinstance(field_obj, Association):
        return {}  # HasOne and HasMany are not direct attributes.
    attr_name = field_obj.get_attribute_name()
    return {attr_name: field_obj} if attr_name is not None else {}


def unique_fields(class_or_instance: type[Element] | Element) -> dict[str, Field]:
    """Return the attributes marked ``unique``, keyed by attribute name."""
    return {
        field_name: field_obj
        for field_name, field_obj in attributes(class_or_instance).items()
        if field_obj.unique
    }


def declared_fields(
    class_or_instance: type[Element] | Element,
) -> dict[str, Field]:
    """Return the declared fields of the element, keyed by name.

    The internal ``_version`` and ``_metadata`` fields are left out.

    Raises:
        IncorrectUsageError: When the element has no fields.
    """
    try:
        fields_dict = dict(getattr(class_or_instance, _FIELDS))
        fields_dict.pop("_version", None)
        fields_dict.pop("_metadata", None)
    except AttributeError as e:
        raise IncorrectUsageError(f"{class_or_instance} does not have fields") from e

    return fields_dict


def association_fields(
    class_or_instance: type[Element] | Element,
) -> dict[str, Field]:
    """Return the ``HasOne`` and ``HasMany`` fields of the element, keyed by name."""
    from protean.fields.association import Association  # noqa: PLC0415

    return {
        field_name: field_obj
        for field_name, field_obj in declared_fields(class_or_instance).items()
        if isinstance(field_obj, Association)
    }


def has_association_fields(class_or_instance: type[Element] | Element) -> bool:
    """Return whether the element has ``HasOne`` or ``HasMany`` fields."""
    return bool(association_fields(class_or_instance))


def reference_fields(
    class_or_instance: type[Element] | Element,
) -> dict[str, Field]:
    """Return the ``Reference`` fields of the element, keyed by name."""
    from protean.fields.association import Reference  # noqa: PLC0415

    return {
        field_name: field_obj
        for field_name, field_obj in declared_fields(class_or_instance).items()
        if isinstance(field_obj, Reference)
    }


def value_object_fields(
    class_or_instance: type[Element] | Element,
) -> dict[str, Field]:
    """Return the fields that embed one value object, keyed by name.

    Both a ``ValueObject`` field and a field annotated with a value object
    class, alone or with ``| None``, are returned.
    """
    from protean.fields.embedded import (  # noqa: PLC0415
        ValueObject,
        embedded_value_object_cls,
    )

    return {
        field_name: field_obj
        for field_name, field_obj in declared_fields(class_or_instance).items()
        if isinstance(field_obj, ValueObject)
        or embedded_value_object_cls(field_obj) is not None
    }


def _is_computed(cls: type, name: str) -> bool:
    """Return whether ``name`` is a ``@computed`` field of ``cls``."""
    field = getattr(cls, _FIELDS, {}).get(name)
    return field is not None and field.computed


def _stored_field_names(cls: type) -> list[str]:
    """Return the names of the fields of ``cls`` that hold a value, in the order declared."""
    return [
        name for name, field in getattr(cls, _FIELDS, {}).items() if not field.computed
    ]


@contextlib.contextmanager
def ignoring_failed_methods() -> Iterator[None]:
    """Let ``to_dict()`` write ``None`` for a ``@computed`` field that cannot be written.

    Only a caller that throws the computed values away may use it.
    """
    token = _ignores_failed_methods.set(True)
    try:
        yield
    finally:
        _ignores_failed_methods.reset(token)


def _field_value(instance: Any, name: str) -> Any:
    """Return the value of field ``name``, or ``None`` when the instance holds none.

    An exception from the method of a ``@computed`` field propagates, except
    inside :func:`ignoring_failed_methods`.
    """
    field = getattr(type(instance), _FIELDS, {}).get(name)
    if field is None or not field.computed:
        return getattr(instance, name, None)
    if not _ignores_failed_methods.get():
        return getattr(instance, name)
    try:
        value = getattr(instance, name)
        # The method can return a value that its type cannot write.
        field.as_dict(value)
    except Exception:  # noqa: BLE001 - the method can raise any error
        return None
    return value


def _in_event_sourced_cluster(entity_cls: type) -> bool:
    """Return whether ``entity_cls`` is an event-sourced aggregate or an entity inside one.

    The check follows ``part_of`` from class to class. The constructor refuses
    an entity with a time-role field until the chain holds only registered
    classes.
    """
    meta = getattr(entity_cls, "meta_", None)
    # ``Domain.init()`` sets ``aggregate_cluster``. Before it, the ``part_of``
    # chain leads to the aggregate when it names classes.
    element: Any = getattr(meta, "aggregate_cluster", None) or entity_cls
    seen: set[type] = set()
    while isinstance(element, type) and element not in seen:
        seen.add(element)
        element_meta = getattr(element, "meta_", None)
        if getattr(element_meta, "is_event_sourced", False):
            return True
        element = getattr(element_meta, "part_of", None)
    return False
