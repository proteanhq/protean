"""Helpers for the state an event-sourced aggregate starts a replay with and ends it with."""

import weakref
from collections.abc import Collection, Iterator, Mapping
from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING, Any, cast

from pydantic_core import PydanticUndefined, SchemaValidator, core_schema

from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Reference
from protean.fields.association import Association
from protean.fields.basic import ValueObjectList
from protean.fields.canonical_json import canonical_json
from protean.fields.child import child_rules
from protean.fields.resolved import ResolvedField, json_form
from protean.fields.spec import FieldSpec, time_role_fields
from protean.utils.from_dict import (
    _accepts_none,
    _merge_nested_error,
    _Nested,
    _nested_dicts,
    _nested_target,
    _Shape,
    build_from_dict,
)
from protean.utils.reflection import (
    _ID_FIELD_NAME,
    _is_computed,
    association_fields,
    declared_fields,
    ignoring_failed_methods,
    reference_fields,
)

if TYPE_CHECKING:
    from protean.core.aggregate import BaseAggregate
    from protean.core.entity import BaseEntity

_COLLECTION_FACTORIES = (list, set, dict)

_DEFAULT_CONVERTERS: weakref.WeakKeyDictionary[type, dict[str, SchemaValidator]] = (
    weakref.WeakKeyDictionary()
)


def starting_values(cls: type["BaseAggregate"]) -> dict[str, Any]:
    """Return a new value for each model field of ``cls`` that a replay starts with.

    A constant default passes through the field's own type and validators. A
    validator that reads other fields sees none of them. A ``list``, ``set`` or
    ``dict`` factory gives a new empty collection. The identifier, whatever its
    default, and every other field get ``None``. No other factory runs.
    """
    values: dict[str, Any] = dict.fromkeys(cls.model_fields)
    # An identifier that holds a value refuses another one, so a default would
    # refuse the identifier that the creation event carries.
    unset = {*time_role_fields(cls), getattr(cls, _ID_FIELD_NAME, None)}
    for name in cls.model_fields:
        if name in unset:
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

    A field of a child or a value object is named by its path from
    ``entity_cls``, such as ``items.placed_on``. A ``@computed`` field is
    skipped, because a load ignores its stored value.
    """
    names = [
        name
        for name, info in entity_cls.model_fields.items()
        if info.default_factory is not None
        and name not in values
        and _repeatable_default(entity_cls, name) is PydanticUndefined
    ]
    for name, stored in values.items():
        if _is_computed(entity_cls, name):
            continue
        nested = _nested_target(entity_cls, name)
        if nested is None:
            continue
        for item in _nested_dicts(nested, stored):
            names.extend(
                f"{name}.{path}"
                for path in unstored_factory_fields(nested.target, item)
            )
    return list(dict.fromkeys(names))


def _converted_default(cls: type["BaseAggregate"], name: str, default: Any) -> Any:
    """Return ``default`` as the constructor converts it.

    A default that fails its own field's checks comes back unconverted, because
    an event may still replace it.
    """
    converter = _default_converter(cls, name)
    try:
        values, _, _ = converter.validate_python({name: default})
        return values[name]
    except Exception:  # noqa: BLE001 - a converter of the class can raise any error
        return default


def _default_converter(cls: type["BaseAggregate"], name: str) -> SchemaValidator:
    """Return a validator that takes field ``name`` of ``cls`` alone, built once per class.

    It runs the schema that Pydantic compiled for the field, so every validator
    that the constructor runs on the field runs here too.
    """
    converters = _DEFAULT_CONVERTERS.setdefault(cls, {})
    if name not in converters:
        field_schemas, definitions, config = _compiled_fields(cls)
        schema: Any = core_schema.model_fields_schema(
            {name: core_schema.model_field(field_schemas[name]["schema"])}
        )
        if definitions:
            schema = core_schema.definitions_schema(schema, definitions)
        converters[name] = SchemaValidator(schema, config)
    return converters[name]


def _compiled_fields(cls: type["BaseAggregate"]) -> tuple[Any, list[Any], Any]:
    """Return the field schemas, shared definitions and config that Pydantic compiled for ``cls``."""
    definitions: list[Any] = []
    config: Any = None
    node: Any = cls.__pydantic_core_schema__
    # Model validators and shared definitions wrap the ``model-fields`` node.
    while node["type"] != "model-fields":
        if node["type"] == "definitions":
            definitions = node["definitions"]
        config = node.get("config", config)
        node = node["schema"]
    return node["fields"], definitions, config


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
    # A child class can define ``__len__`` or ``__bool__``, so a child can be falsy.
    return next(_held_children(aggregate), None) is None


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
        if isinstance(held, list):
            yield from held
        elif held is not None:
            yield held


def fields_left_none(aggregate: "BaseAggregate") -> list[str]:
    """Return the fields of ``aggregate`` that refuse ``None`` and hold ``None``.

    The scan reads ``__dict__`` and the loaded children, because reading a time
    field that holds no value raises ``IncorrectUsageError``. It skips a
    ``@computed`` field, which holds no value of its own.
    """
    return [
        name
        for name, declared in declared_fields(aggregate).items()
        if not declared.computed
        and _refuses_none(declared)
        and _holds_none(aggregate, name, declared)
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
    required, because the parent sets it. A child that a ``to_dict()`` override
    leaves out or writes in another form is written with its own ``to_dict()``.
    ``@computed`` fields are left out at every depth, and a method that raises
    does not fail the call, because rebuild mode ignores their values. A
    ``@computed`` field that only a subclass of a field's class declares stays,
    so the field's class refuses the values and never replaces the subclass.
    """
    with ignoring_failed_methods():
        values = entity.to_dict()
        _complete_values(entity, values, parent_link=None)
    _drop_computed_values(type(entity), values)
    return values


def _drop_computed_values(cls: type, values: dict[str, Any]) -> None:
    for name in list(values):
        if _is_computed(cls, name):
            del values[name]
        elif (nested := _nested_target(cls, name)) is not None:
            for item in _nested_dicts(nested, values[name]):
                _drop_computed_values(nested.target, item)


def checked_values(entity: "BaseEntity") -> dict[str, Any]:
    """Return ``rebuild_values()`` of ``entity`` with each object of a subclass built.

    A field also takes an instance of a subclass of its class. The field's class
    would refuse the values that the subclass adds.

    Raises:
        ValidationError: The values of an object of a subclass fail its checks.
    """
    return _build_subclass_values(entity, rebuild_values(entity))


def _build_subclass_values(element: Any, values: dict[str, Any]) -> dict[str, Any]:
    cls = type(element)
    associations = association_fields(cls)
    for name, written in values.items():
        nested = _nested_target(cls, name)
        if nested is None:
            continue
        held = (
            cast(Association, associations[name]).get_cached_value(element, None)
            if name in associations
            else element.__dict__.get(name)
        )
        try:
            values[name] = _build_subclass_items(nested, held, written)
        except ValidationError as err:
            errors: dict[str, list[str]] = {}
            codes: list[str] = []
            _merge_nested_error(errors, codes, name, err, nested.prefixed)
            raise ValidationError(errors, codes=codes) from err
    return values


def _build_subclass_items(nested: _Nested, held: Any, written: Any) -> Any:
    """Return ``written``, the stored form of ``held``, with each object of a subclass built."""
    if nested.shape is _Shape.SINGLE:
        return _build_subclass_item(nested, held, written)
    if not isinstance(held, Collection) or len(held) != len(written):
        return written
    if isinstance(held, AbstractSet):
        # ``json_form()`` writes the items of a set in this order.
        with ignoring_failed_methods():
            held = sorted(held, key=lambda item: canonical_json(json_form(item)))
    if isinstance(held, Mapping):
        pairs = zip(held.values(), written.items(), strict=True)
        return {
            key: _build_subclass_item(nested, item, form) for item, (key, form) in pairs
        }
    return [
        _build_subclass_item(nested, item, form)
        for item, form in zip(held, written, strict=True)
    ]


def _build_subclass_item(nested: _Nested, held: Any, written: Any) -> Any:
    if nested.inner is not None:
        return _build_subclass_items(nested.inner, held, written)
    if not (isinstance(held, nested.target) and isinstance(written, dict)):
        return written
    if type(held) is nested.target:
        return _build_subclass_values(held, written)
    # The stored form holds only the fields of the class that the field names.
    with ignoring_failed_methods():
        values = {**cast(Any, held).to_dict(), **written}
    _drop_unset_lists(held, values)
    return build_from_dict(
        type(held), _build_subclass_values(held, values), rebuild=True
    )


def _drop_unset_lists(element: Any, values: dict[str, Any]) -> None:
    """Remove each ``ValueObjectList`` of ``element`` that holds ``None`` and has a default."""
    for name, declared in declared_fields(element).items():
        # The constructor gives an absent ``ValueObjectList`` ``None`` and turns a
        # given ``None`` into the field's default.
        if (
            isinstance(declared, ValueObjectList)
            and declared.default is not None
            and values.get(name, ...) is None
        ):
            del values[name]


def _complete_values(
    entity: "BaseEntity", values: dict[str, Any], parent_link: str | None
) -> None:
    """Add the links of ``entity`` and its children to ``values``, and drop their unset lists."""
    values.update(_links(entity, parent_link))
    _drop_unset_lists(entity, values)
    for name, field_obj in association_fields(entity).items():
        descriptor = cast(Association, field_obj)
        link_to_entity = descriptor._linked_attribute(type(entity))
        held = descriptor.get_cached_value(entity, None)
        if isinstance(held, list):
            children = _written_children(held, values.get(name))
            if held:
                values[name] = children
            for child, child_values in zip(held, children, strict=True):
                _complete_values(child, child_values, link_to_entity)
        elif held is not None:
            [values[name]] = _written_children([held], [values.get(name)])
            _complete_values(held, values[name], link_to_entity)


def _links(entity: "BaseEntity", parent_link: str | None) -> dict[str, Any]:
    """Return the links ``entity`` holds in JSON form, without a ``parent_link`` that is optional."""
    return {
        name: json_form(entity.__dict__[name])
        for reference in reference_fields(entity).values()
        for name, _ in cast(Reference, reference).link_fields()
        if entity.__dict__.get(name) is not None
        and (name != parent_link or reference.required)
    }


def _written_children(held: list["BaseEntity"], written: Any) -> list[dict[str, Any]]:
    """Return ``written`` when it holds one dict for each child in ``held``, else the ``to_dict()`` of each."""
    if (
        isinstance(written, list)
        and len(written) == len(held)
        and all(isinstance(item, dict) for item in written)
    ):
        return written
    return [child.to_dict() for child in held]
