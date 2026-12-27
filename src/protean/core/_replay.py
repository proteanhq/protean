"""Helpers for the state an event-sourced aggregate starts a replay with and ends it with."""

import warnings
import weakref
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Annotated, Any, cast

from pydantic import BaseModel, create_model, field_validator
from pydantic_core import PydanticUndefined

from protean.fields import HasMany, HasOne, Reference
from protean.fields.association import Association
from protean.fields.child import child_rules
from protean.fields.resolved import ResolvedField, json_form
from protean.fields.spec import FieldSpec, time_role_fields
from protean.utils.from_dict import _accepts_none
from protean.utils.reflection import (
    _ID_FIELD_NAME,
    association_fields,
    declared_fields,
    reference_fields,
)

if TYPE_CHECKING:
    from protean.core.aggregate import BaseAggregate
    from protean.core.entity import BaseEntity

_COLLECTION_FACTORIES = (list, set, dict)

_DEFAULT_CONVERTERS: weakref.WeakKeyDictionary[type, dict[str, type[BaseModel]]] = (
    weakref.WeakKeyDictionary()
)


def starting_values(cls: type["BaseAggregate"]) -> dict[str, Any]:
    """Return a new value for each model field of ``cls`` that a replay starts with.

    A constant default passes through the field's own type and validators. A
    validator that reads other fields sees none of them. A ``list``, ``set`` or
    ``dict`` factory gives a new empty collection. Every other field gets
    ``None``, and no other factory runs.
    """
    values: dict[str, Any] = dict.fromkeys(cls.model_fields)
    time_roles = time_role_fields(cls)
    for name in cls.model_fields:
        if name in time_roles:
            continue
        default = _repeatable_default(cls, name)
        if default is not PydanticUndefined:
            values[name] = _converted_default(cls, name, default)
    return values


def _repeatable_default(cls: type["BaseEntity"], name: str) -> Any:
    """Return the default of ``name`` when each call gives the same value, else ``PydanticUndefined``."""
    info = cls.model_fields[name]
    factory: Any = info.default_factory
    if factory is None:
        return info.get_default()
    if any(factory is collection for collection in _COLLECTION_FACTORIES):
        return factory()
    specs: Mapping[str, FieldSpec] = getattr(cls, "__protean_field_meta__", {})
    spec = specs.get(name)
    # ``List(default=["a"])`` declares a constant, and its field holds a
    # factory that copies the constant.
    if (
        spec is not None
        and spec.default_factory is None
        and isinstance(spec.default, (list, dict))
        and not callable(spec.default)
    ):
        return type(spec.default)(spec.default)
    return PydanticUndefined


def unstored_factory_fields(
    entity_cls: type["BaseEntity"], values: Mapping[str, Any]
) -> list[str]:
    """Return the fields absent from the data ``values`` that only a non-repeatable factory could fill.

    A child's field is named by its path from ``entity_cls``, such as
    ``items.placed_on``.
    """
    names = [
        name
        for name, info in entity_cls.model_fields.items()
        if info.default_factory is not None
        and name not in values
        and _repeatable_default(entity_cls, name) is PydanticUndefined
    ]
    for name, descriptor in association_fields(entity_cls).items():
        loaded = values.get(name)
        child_cls = cast(Association, descriptor).to_cls
        for child in loaded if isinstance(loaded, list) else [loaded]:
            if isinstance(child, Mapping) and isinstance(child_cls, type):
                names.extend(
                    f"{name}.{path}"
                    for path in unstored_factory_fields(child_cls, child)
                )
    return list(dict.fromkeys(names))


def _converted_default(cls: type["BaseAggregate"], name: str, default: Any) -> Any:
    """Return ``default`` as the constructor converts it.

    A default that fails its own field's checks comes back unconverted, because
    an event may still replace it.
    """
    converter = _default_converter(cls, name)
    try:
        return getattr(converter.model_validate({name: default}), name)
    except Exception:  # noqa: BLE001 - a converter of the class can raise any error
        return default


def _default_converter(cls: type["BaseAggregate"], name: str) -> type[BaseModel]:
    """Return a model that holds field ``name`` of ``cls`` alone, built once per class."""
    converters = _DEFAULT_CONVERTERS.setdefault(cls, {})
    if name not in converters:
        info = cls.model_fields[name]
        annotation: Any = info.annotation
        if info.metadata:
            annotation = Annotated[(annotation, *info.metadata)]
        definitions: dict[str, Any] = {name: (annotation, ...)}
        validators = {
            key: cast(Any, field_validator)(name, mode=declared.info.mode)(
                declared.func
            )
            for key, declared in cls.__pydantic_decorators__.field_validators.items()
            if name in declared.info.fields or "*" in declared.info.fields
        }
        with warnings.catch_warnings():
            # Pydantic already warned about a name such as ``schema`` when the
            # aggregate class was built.
            warnings.simplefilter("ignore", UserWarning)
            converters[name] = create_model(
                f"{cls.__name__}Default",
                __config__=cls.model_config,
                __validators__=validators,
                **definitions,
            )
    return converters[name]


def holds_starting_state(aggregate: "BaseAggregate", blank: "BaseAggregate") -> bool:
    """Return whether ``aggregate`` holds the values of ``blank``, its identity aside.

    An identifier the caller passed to the constructor gives ``False``. One that
    Protean generated or that ``_create_new`` set does not.
    """
    cls = type(aggregate)
    id_field_name = getattr(cls, _ID_FIELD_NAME, None)
    if id_field_name in aggregate.__pydantic_fields_set__:
        return False
    for name in _stored_names(cls):
        if name != id_field_name and not _same_value(
            aggregate.__dict__.get(name), blank.__dict__.get(name)
        ):
            return False
    return not any(_held_children(aggregate))


def _stored_names(cls: type["BaseEntity"]) -> list[str]:
    """Return the names under which ``__dict__`` holds the fields and links of ``cls``."""
    names = [
        name
        for name, declared in declared_fields(cls).items()
        if not isinstance(declared, (Association, Reference))
    ]
    return names + [
        link
        for reference in reference_fields(cls).values()
        for link, _ in cast(Reference, reference).link_fields()
    ]


def _same_value(left: Any, right: Any) -> bool:
    # ``1 == True``, and an unequal type is a value someone assigned.
    if type(left) is not type(right):
        return False
    try:
        return bool(left == right)
    except Exception:  # noqa: BLE001 - the ``__eq__`` of a value can raise any error
        return False


def _held_children(entity: "BaseEntity") -> Iterator["BaseEntity"]:
    for descriptor in association_fields(entity).values():
        held = cast(Association, descriptor).get_cached_value(entity, None)
        yield from held if isinstance(held, list) else [held] if held else []


def fields_left_none(aggregate: "BaseAggregate") -> list[str]:
    """Return the fields of ``aggregate`` that refuse ``None`` and hold ``None``.

    The scan reads ``__dict__`` and the loaded children, because reading a time
    field that holds no value raises ``IncorrectUsageError``.
    """
    return [
        name
        for name, declared in declared_fields(aggregate).items()
        if _refuses_none(declared) and _holds_none(aggregate, name, declared)
    ]


def _holds_none(aggregate: "BaseAggregate", name: str, declared: Any) -> bool:
    if isinstance(declared, Reference):
        return all(
            aggregate.__dict__.get(link) is None for link, _ in declared.link_fields()
        )
    if isinstance(declared, HasOne):
        return declared.get_cached_value(aggregate, None) is None
    return aggregate.__dict__.get(name) is None


def _refuses_none(declared: Any) -> bool:
    """Return whether the field ``declared`` takes no ``None``.

    A list of child entities is never ``None``, so it returns ``False`` for one.
    """
    if isinstance(declared, ResolvedField):
        return not _accepts_none(declared)
    if isinstance(declared, HasOne):
        rules = child_rules(declared)
        return rules is not None and not rules.accepts_none
    return not isinstance(declared, HasMany) and bool(declared.required)


def rebuild_values(entity: "BaseEntity") -> dict[str, Any]:
    """Return ``to_dict()`` of ``entity`` with the link of each ``Reference`` in its tree.

    ``to_dict()`` leaves links out, and rebuild mode refuses an absent required
    one. A child's link to the parent that holds it is left out unless it is
    required, because the parent sets it.
    """
    values = entity.to_dict()
    _add_links(entity, values, parent_link=None)
    return values


def _add_links(
    entity: "BaseEntity", values: dict[str, Any], parent_link: str | None
) -> None:
    values.update(_links(entity, parent_link))
    for name, field_obj in association_fields(entity).items():
        descriptor = cast(Association, field_obj)
        link_to_entity = descriptor._linked_attribute(type(entity))
        held = descriptor.get_cached_value(entity, None)
        for child, child_values in _written_children(held, values.get(name)):
            _add_links(child, child_values, link_to_entity)


def _links(entity: "BaseEntity", parent_link: str | None) -> dict[str, Any]:
    """Return the links ``entity`` holds in JSON form, without a ``parent_link`` that is optional."""
    return {
        name: json_form(entity.__dict__[name])
        for reference in reference_fields(entity).values()
        for name, _ in cast(Reference, reference).link_fields()
        if entity.__dict__.get(name) is not None
        and (name != parent_link or reference.required)
    }


def _written_children(
    held: Any, written: Any
) -> Iterator[tuple["BaseEntity", dict[str, Any]]]:
    """Yield each child in ``held`` with the dict ``to_dict()`` wrote for it."""
    if isinstance(held, list):
        yield from zip(held, written, strict=True)
    elif held is not None:
        yield held, written
