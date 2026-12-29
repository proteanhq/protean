"""The builder behind ``from_dict``, shared by every element kind that declares fields."""

import inspect
import types
import typing
from collections.abc import Collection, Iterable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from enum import Enum
from typing import Any, NamedTuple, Protocol, TypeGuard, cast

from pydantic_core import PydanticUndefined

from protean.exceptions import ValidationError
from protean.fields.association import (
    HasMany,
    HasOne,
    Reference,
    check_assigned_type,
)
from protean.fields.base import flatten_field_messages, merge_field_messages
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import ValueObject, _DescriptorRefusesDict
from protean.fields.resolved import (
    ResolvedField,
    _item_type,
    _sole_member,
    holds_json_items,
)
from protean.fields.spec import (
    _UNSET,
    FieldSpec,
    _is_list_input,
    drop_unset_time_roles,
    field_text,
    fill_time_roles,
    rebuilding,
    replaces_only_default,
    time_role_fields,
)
from protean.utils import DomainObjects, _ensure_from_dict_input
from protean.utils.class_form import COPIED_FROM
from protean.utils.reflection import (
    _FIELDS,
    _in_event_sourced_cluster,
    _is_computed,
)

UNDERSCORE_KEY_MESSAGE = "is an internal key, and from_dict does not take it"
COMPUTED_KEY_MESSAGE = "is a `@computed` field, and from_dict does not take it"
INIT_FALSE_KEY_MESSAGE = "is an `init=False` field, and from_dict does not take it"
# No field can take this name, and every element kind refuses an undeclared key
# at the field checks, before it links children or runs an invariant.
_PROBE_KEY = "from_dict probe"


class _Buildable(Protocol):
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Any: ...


class _Shape(Enum):
    """How a field's value holds nested objects."""

    SINGLE = "single"
    LIST = "list"
    # A ``HasMany`` field takes a list of children or one child.
    CHILDREN = "children"
    MAPPING = "mapping"


class _Nested(NamedTuple):
    """The class a field's nested dicts are built as, and how the field holds them."""

    target: type
    shape: _Shape
    # Whether a nested error gets the field name as its prefix, as in ``addr.city``.
    prefixed: bool
    # Whether a mapping that is not a dict builds the object too.
    any_mapping: bool = False
    # How each item holds the objects, when the items are collections themselves.
    inner: "_Nested | None" = None


def build_from_dict[T](
    cls: type[T],
    data: object,
    *,
    rebuild: bool = False,
    new_keys: Collection[str] | None = None,
) -> T:
    """Build ``cls`` from ``data`` through its constructor.

    Create mode refuses underscore, ``init=False`` and ``@computed`` keys, and
    the constructor fills what ``data`` leaves out. Rebuild mode ignores a
    ``@computed`` key. It also takes ``init=False`` keys, the underscore keys
    that ``to_dict()`` of ``cls`` writes and the link name of a ``Reference``
    that starts with an underscore. It generates no identity and fills no time
    field from the clock.

    ``new_keys`` names the keys whose values are new input inside a rebuild of a
    value object. They reach the constructor as given, and it refuses a dict
    where a value object is expected.

    Raises:
        TypeError: ``data`` is not a dict.
        ValidationError: A key is refused, a nested object fails to build, a
            value that rebuild mode does not generate is absent, or the
            constructor raises. One error holds the failures of the whole tree.
            After a refused underscore or ``init=False`` key, a refused stored
            value, an absent value or a failed nested build, the outer class
            runs its field checks and no ``post`` invariant. Among the values
            passed to the constructor, the error then also names each ``HasOne``
            or ``HasMany`` value of the wrong type, and each ``ValueObject``
            value of a projection whose check raises ``ValidationError``. A
            class with its own ``__init__`` gets neither, because that method
            can convert the values. When the constructor call raises an
            exception other than ``ValidationError``, such as a ``RuntimeError``
            from a validator, the error leaves out the errors of that call and
            keeps the rest. When the check of a projection's ``ValueObject``
            value raises one, the error leaves out only that value.
    """
    _ensure_from_dict_input(cls, data)
    assert isinstance(data, dict)  # for the type checker, after the check above
    new = new_keys or ()
    values = {
        key: value if key in new else _copy_tree(value, exact=rebuild)
        for key, value in data.items()
    }

    errors: dict[str, list[str]] = {}
    codes: list[str] = []
    _refuse_keys(cls, values, errors, rebuild)
    failed = _build_nested_values(cls, values, errors, codes, rebuild, new)
    missing: set[str] = set()
    if rebuild:
        failed |= _refuse_stored_key_values(cls, values, errors)
        missing = _settle_absent_fields(cls, values, errors, failed)
        if "_metadata" in _stored_keys(cls):
            # The message keeps the lineage and store positions of its metadata.
            values["_rebuild"] = True
    only_outer = new_keys is not None
    if not errors:
        return _construct(cls, values, rebuild, only_outer)

    # Pydantic calls the default factory of an absent field even when another
    # field fails, and the factory of a missing field generates an identity.
    values.update(dict.fromkeys(missing))
    # The probe key makes the constructor stop at the field checks, as it stops
    # on a bad value. It then reports the root errors and builds nothing.
    # An input key of the same name keeps its own error.
    probe = set() if _PROBE_KEY in values else {_PROBE_KEY}
    try:
        _construct(cls, {**values, _PROBE_KEY: None}, rebuild, only_outer)
    except ValidationError as err:
        _merge_root_error(errors, codes, err, failed | missing | probe)
    except Exception:  # noqa: BLE001, S110
        # The class's own code, such as a validator or an ``__init__`` with
        # named parameters, can fail on the incomplete values or the probe key.
        # The error then holds what the other checks find.
        pass
    _check_unassigned_values(cls, values, errors, codes, rebuild)
    # Items of one list that fail the same check give the same message once.
    raise ValidationError(
        {key: list(dict.fromkeys(texts)) for key, texts in errors.items()},
        codes=list(dict.fromkeys(codes)),
    )


def _check_unassigned_values(
    cls: type,
    values: dict[str, Any],
    errors: dict[str, list[str]],
    codes: list[str],
    rebuild: bool,
) -> None:
    """Add the error of each value that the constructor of ``cls`` assigns after its field checks.

    The constructor assigns the ``HasOne`` and ``HasMany`` values of an
    aggregate or entity, and the ``ValueObject`` values of a projection, only
    when Pydantic's field checks pass. This function assigns and links nothing,
    and it skips a class that defines its own ``__init__``.
    """
    if _defines_init(cls):
        # That ``__init__`` can convert a value before the base class checks it.
        return
    fields: Mapping[str, Any] = getattr(cls, _FIELDS, {})
    for name, value in values.items():
        try:
            _check_unassigned_value(cls, fields.get(name), value, rebuild)
        except ValidationError as err:
            _merge_nested_error(errors, codes, name, err, prefixed=False)


def _defines_init(cls: type) -> bool:
    """Return whether ``cls`` replaces the ``__init__`` of the element base that sets its ``element_type``."""
    base = next((held for held in cls.__mro__ if "element_type" in vars(held)), cls)
    return inspect.getattr_static(cls, "__init__") is not inspect.getattr_static(
        base, "__init__"
    )


def _check_unassigned_value(
    cls: type, field: object, value: Any, rebuild: bool
) -> None:
    """Raise ``ValidationError`` when ``value`` has the wrong type for an association of ``cls``.

    On a projection, raise the ``ValidationError`` of a ``ValueObject`` field's
    check, and ignore any other exception from it. A field whose class is still
    a name is not checked, nor is any other field.
    """
    # Every other element kind checks its value object fields with its other fields.
    element_type = getattr(cls, "element_type", None)
    if element_type in (DomainObjects.AGGREGATE, DomainObjects.ENTITY):
        if isinstance(field, (HasOne, HasMany)) and isinstance(field.to_cls, type):
            check_assigned_type(field, value)
    elif (
        element_type == DomainObjects.PROJECTION
        and isinstance(field, ValueObject)
        and isinstance(field.value_object_cls, type)
    ):
        try:
            with rebuilding(rebuild):
                field._load_assigned(value)
        except ValidationError:
            raise
        except Exception:  # noqa: BLE001, S110
            # A validator of the field can raise anything. The errors of the
            # other fields are the ones to report.
            pass


def _construct[T](
    cls: type[T], values: dict[str, Any], rebuild: bool, only_outer: bool
) -> T:
    """Call the constructor of ``cls``, inside ``rebuilding()`` when ``rebuild`` is true.

    With ``only_outer``, any other object the constructor builds is new input.
    """
    if not only_outer:
        with rebuilding(rebuild):
            return cls(**values)
    instance = cls.__new__(cls)
    with rebuilding(only=instance):
        cls.__init__(instance, **values)
    return instance


def _copy_tree(value: Any, *, exact: bool) -> Any:
    """Return ``value`` with every dict and list in it copied, and other values kept.

    With ``exact``, an instance of a ``dict`` or ``list`` subclass is kept too,
    because a rebuild can pass the live value of a custom field type.
    """
    if type(value) is dict or (not exact and isinstance(value, dict)):
        return {key: _copy_tree(item, exact=exact) for key, item in value.items()}
    if type(value) is list or (not exact and isinstance(value, list)):
        return [_copy_tree(item, exact=exact) for item in value]
    return value


def _stored_keys(cls: type) -> Mapping[str, type]:
    """Return the underscore keys that ``to_dict()`` of ``cls`` writes, with the type of each value."""
    keys: Mapping[str, type] = getattr(cls, "_rebuild_keys", {})
    return keys


def _link_names(cls: type) -> set[str]:
    """Return the name of each link that the ``Reference`` fields of ``cls`` store."""
    return {
        name
        for field in getattr(cls, _FIELDS, {}).values()
        if isinstance(field, Reference)
        for name, _ in field.link_fields()
    }


def _refuse_keys(
    cls: type, values: dict[str, Any], errors: dict[str, list[str]], rebuild: bool
) -> None:
    """Remove each key that ``from_dict`` does not take from ``values`` and add its error.

    Create mode refuses every underscore key and ``init=False`` key. Rebuild
    mode refuses the underscore keys that are neither stored keys nor link names
    of ``cls``. Both modes remove the key of a ``@computed`` field, and only
    create mode adds an error for it.
    """
    _drop_computed_keys(cls, values, errors, rebuild)
    specs: Mapping[str, Any] = getattr(cls, "__protean_field_meta__", {})
    stored = _stored_keys(cls) if rebuild else {}
    for key in list(values):
        if isinstance(key, str) and key.startswith("_"):
            # A repository load passes each link under its own name.
            if key in stored or (rebuild and key in _link_names(cls)):
                continue
            message = UNDERSCORE_KEY_MESSAGE
        elif not rebuild and (spec := specs.get(key)) is not None and not spec.init:
            message = INIT_FALSE_KEY_MESSAGE
        else:
            continue
        del values[key]
        errors.setdefault(key, []).append(message)


def _drop_computed_keys(
    cls: type, values: dict[str, Any], errors: dict[str, list[str]], rebuild: bool
) -> None:
    for key in [name for name in values if _is_computed(cls, name)]:
        del values[key]
        if not rebuild:
            errors.setdefault(key, []).append(COMPUTED_KEY_MESSAGE)


def _refuse_stored_key_values(
    cls: type, values: dict[str, Any], errors: dict[str, list[str]]
) -> set[str]:
    """Remove each stored underscore key that holds a value of the wrong type and add its error.

    ``None`` counts as absent. Returns the names of the removed keys.
    """
    failed: set[str] = set()
    for key, held in _stored_keys(cls).items():
        value = values.get(key)
        # ``bool`` is a subclass of ``int``.
        if value is None or (isinstance(value, held) and not isinstance(value, bool)):
            continue
        del values[key]
        failed.add(key)
        errors.setdefault(key, []).append(f"Input should be of type {held.__name__}")
    return failed


def _settle_absent_fields(
    cls: type, values: dict[str, Any], errors: dict[str, list[str]], failed: set[str]
) -> set[str]:
    """Add an error for each absent field whose value the constructor would generate.

    The fields are the identifier, a time field and an ``auto`` field. An absent
    ``auto`` field that accepts ``None`` gets ``None``. The constructor fills any
    other absent field from its default. The identifier of an aggregate, entity or
    projection counts as absent when it holds ``None``. Returns the names of the
    fields with an error.
    """
    time_fields: list[str] = []
    for owner, name in _time_fields(cls):
        if _events_set_times(owner):
            # ``to_dict()`` writes ``None`` for a time field that no event has set yet.
            if values.get(name, ...) is None:
                del values[name]
        else:
            time_fields.append(name)
    identity_fields = _generated_identity_fields(cls)
    _drop_none_identity(cls, values, identity_fields)
    missing: set[str] = set()
    for name in dict.fromkeys([*identity_fields, *time_fields]):
        if name in values or name in failed:
            continue
        field = identity_fields.get(name)
        if field is not None and not field.identifier and _accepts_none(field):
            values[name] = None
            continue
        missing.add(name)
        errors.setdefault(name, []).append(
            field_text(_declaring_class(cls, name), name, "required") or "is required"
        )
    return missing


def _drop_none_identity(
    cls: type, values: dict[str, Any], identity_fields: Mapping[str, ResolvedField]
) -> None:
    """Remove the identifier of an aggregate, entity or projection when it holds ``None``."""
    if getattr(cls, "element_type", None) not in (
        DomainObjects.AGGREGATE,
        DomainObjects.ENTITY,
        DomainObjects.PROJECTION,
    ):
        return
    for name, field in identity_fields.items():
        if field.identifier and values.get(name, ...) is None:
            del values[name]


def _declaring_class(cls: type, name: str) -> type:
    """Return the class whose field specs describe the field ``name`` of ``cls``.

    A fact event class, and a value object class made from an entity, copies the
    fields of its source and holds no field specs for them. A subclass of such a
    class describes only the fields that it declares.
    """
    source: type | None = getattr(cls, COPIED_FROM, None)
    if source is None or name not in getattr(source, _FIELDS, {}):
        return cls
    for klass in cls.__mro__:
        if COPIED_FROM in vars(klass):
            break
        if name in inspect.get_annotations(klass) and not replaces_only_default(
            klass, name
        ):
            return cls
    return source


def _time_fields(cls: type) -> list[tuple[type, str]]:
    """Return the time fields of ``cls``, each with the class whose field specs describe it."""
    source: type | None = getattr(cls, COPIED_FROM, None)
    if source is None:
        return [(cls, name) for name in time_role_fields(cls)]
    # A value object class can leave out fields of its source.
    copied = [
        (source, name)
        for name in time_role_fields(source)
        if name in getattr(cls, _FIELDS, {}) and _declaring_class(cls, name) is source
    ]
    return copied + [(cls, name) for name in time_role_fields(cls)]


def _generated_identity_fields(cls: type) -> dict[str, ResolvedField]:
    """Return the identifier of ``cls`` and its ``auto`` fields that have no default of their own."""
    return {
        name: field
        for name, field in getattr(cls, _FIELDS, {}).items()
        if isinstance(field, ResolvedField) and _is_generated(cls, name, field)
    }


def _is_generated(cls: type, name: str, field: ResolvedField) -> bool:
    """Return whether the constructor of ``cls`` generates an absent value of ``field``."""
    owner = _declaring_class(cls, name)
    declared = getattr(owner, _FIELDS)[name]
    if not isinstance(declared, ResolvedField):
        # A copy holds a child entity field of its source as a plain field.
        return False
    if declared.identifier:
        # A value object made from an entity gives each identity field ``None``.
        return owner is cls or not _has_plain_default(field)
    specs: Mapping[str, FieldSpec] = getattr(owner, "__protean_field_meta__", {})
    # When ``owner`` is the source of a copied class, its spec does not hold a
    # plain default that a subclass of the copy assigns.
    return _is_auto_field(specs.get(name)) and not _has_plain_default(field)


def _has_plain_default(field: ResolvedField) -> bool:
    return field._field_info.default is not PydanticUndefined


def _is_auto_field(spec: FieldSpec | None) -> bool:
    return (
        spec is not None
        and spec.field_kind == "auto"
        and spec.default is _UNSET
        and spec.default_factory is None
    )


def _accepts_none(field: ResolvedField) -> bool:
    return type(None) in typing.get_args(field._python_type)


def _events_set_times(cls: type) -> bool:
    """Return whether ``cls`` is an event-sourced aggregate or its entity, whose time fields an event sets."""
    return getattr(cls, "element_type", None) in (
        DomainObjects.AGGREGATE,
        DomainObjects.ENTITY,
    ) and _in_event_sourced_cluster(cls)


def fill_generated_values(cls: type, data: dict[str, Any]) -> None:
    """Set each generated value of a new ``cls`` that ``data``, or a nested dict in it, leaves out.

    A ``None`` in an identifier, a unique field or a time field counts as left out.

    The generated values are the ``auto`` fields, an identifier with a default
    or a default factory, and the time fields. The time fields of an
    event-sourced aggregate and its entities lose any value in ``data`` and stay
    unset. Rebuild mode generates none of these values.
    """
    for name, value in data.items():
        nested = _nested_target(cls, name)
        if nested is not None:
            for item in _nested_dicts(nested, value):
                fill_generated_values(nested.target, item)
    _drop_unset_values(cls, data)
    _generate_identity_values(cls, data)
    _set_new_times(cls, data)


def _generate_identity_values(cls: type, data: dict[str, Any]) -> None:
    for name, field in _generated_identity_fields(cls).items():
        if name in data:
            continue
        value = field._field_info.get_default(
            call_default_factory=True, validated_data=data
        )
        if value is not PydanticUndefined:
            data[name] = value


def _set_new_times(cls: type, data: dict[str, Any]) -> None:
    """Fill the absent time fields of ``cls`` from the clock, or drop them all if an event sets them."""
    if _events_set_times(cls):
        # A value object fills its own time fields from the clock, and a replay
        # would read a later clock.
        for name in time_role_fields(cls):
            data.pop(name, None)
    else:
        fill_time_roles(cls, data)


def _drop_unset_values(cls: type, data: dict[str, Any]) -> None:
    """Remove each identifier, unique field and time field of ``cls`` that holds ``None``."""
    for name, field in getattr(cls, _FIELDS, {}).items():
        if (
            isinstance(field, ResolvedField)
            and (field.identifier or field.unique)
            and data.get(name, ...) is None
        ):
            del data[name]
    drop_unset_time_roles(cls, data)


def _nested_dicts(nested: _Nested, value: Any) -> Iterator[dict[str, Any]]:
    """Yield each dict that ``value``, as ``to_dict()`` writes it, holds for ``nested``."""
    items: Collection[Any] = [value]
    if nested.shape in (_Shape.LIST, _Shape.CHILDREN) and isinstance(value, list):
        items = value
    elif nested.shape is _Shape.MAPPING:
        items = value.values() if isinstance(value, dict) else ()
    for item in items:
        if nested.inner is not None:
            yield from _nested_dicts(nested.inner, item)
        elif isinstance(item, dict):
            yield item


def _build_nested_values(
    cls: type,
    values: dict[str, Any],
    errors: dict[str, list[str]],
    codes: list[str],
    rebuild: bool,
    skipped: Collection[str],
) -> set[str]:
    """Replace each nested dict in ``values`` with the object its class builds from it.

    The keys in ``skipped`` keep their values.

    A field with a failed nested build leaves ``values``, and its errors go into
    ``errors`` and ``codes``. Returns the names of those fields.
    """
    failed: set[str] = set()
    for name in list(values):
        if name in skipped:
            continue
        nested = _nested_target(cls, name)
        if nested is None:
            continue
        failures: list[ValidationError] = []
        built = _build_value(nested, values[name], failures, rebuild)
        if not failures:
            values[name] = built
            continue
        del values[name]
        failed.add(name)
        for err in failures:
            _merge_nested_error(errors, codes, name, err, nested.prefixed)
    return failed


def build_stored_value(cls: type, name: str, value: Any) -> Any:
    """Return the stored ``value`` of field ``name`` with each value object dict in it built in rebuild mode.

    ``value`` comes back unchanged when one of its dicts does not build.
    """
    nested = _nested_target(cls, name)
    if nested is None:
        return value
    failures: list[ValidationError] = []
    built = _build_value(nested, value, failures, True)
    return value if failures else built


def rebuild_input(element: Any) -> dict[str, Any]:
    """Return the field values of ``element``, in the form that builds an equal element.

    A field that has a converter gives the JSON form of its value, so the new
    element converts it to an object of its own. A value object that holds such a
    field, directly or in a nested value object, comes back rebuilt. Any other
    value is the one ``element`` holds.
    """
    cls = type(element)
    declared = getattr(cls, _FIELDS, {})
    return {
        name: _field_input(declared.get(name), getattr(element, name))
        for name in cls.model_fields
    }


def _field_input(field: Any, value: Any) -> Any:
    if not (isinstance(field, ResolvedField) and field.has_converter):
        return _unshared(value)
    form = field.as_dict(value)
    # A strict model refuses a list for a set field. JSON dicts and lists are
    # unhashable, so they stay in the list.
    if (
        isinstance(value, AbstractSet)
        and field._conversion is None
        and not holds_json_items(field)
    ):
        return set(form)
    return form


def _unshared(value: Any) -> Any:
    """Return ``value`` with each value object in it rebuilt when it holds a converter field.

    ``value`` itself comes back when it holds no such value object.
    """
    if getattr(type(value), "element_type", None) == DomainObjects.VALUE_OBJECT:
        values = rebuild_input(value)
        if all(item is getattr(value, name) for name, item in values.items()):
            return value
        return build_from_dict(type(value), values, rebuild=True)
    if isinstance(value, Mapping):
        entries = {key: _unshared(item) for key, item in value.items()}
        return value if _same_items(entries.values(), value.values()) else entries
    if isinstance(value, (list, tuple, AbstractSet)):
        items = [_unshared(item) for item in value]
        if _same_items(items, value):
            return value
        # A strict model refuses a list for a set field.
        return set(items) if isinstance(value, AbstractSet) else items
    return value


def _same_items(items: Iterable[Any], others: Iterable[Any]) -> bool:
    return all(item is other for item, other in zip(items, others, strict=True))


def _build_value(
    nested: _Nested, value: Any, failures: list[ValidationError], rebuild: bool
) -> Any:
    """Return ``value`` with each nested dict built, adding each build's error to ``failures``.

    A collection that is neither a list nor a dict comes back as a tuple or a
    read-only mapping, because a strict model refuses it in either form.
    """
    if nested.shape is _Shape.LIST:
        # The items of a set are hashable, so none of them is a dict.
        if not _is_list_input(value) or isinstance(value, AbstractSet):
            return value
        items = [_build_item(nested, item, failures, rebuild) for item in value]
        return items if isinstance(value, list) else tuple(items)
    if nested.shape is _Shape.MAPPING:
        if not isinstance(value, Mapping):
            return value
        built = {
            key: _build_item(nested, item, failures, rebuild)
            for key, item in value.items()
        }
        return built if isinstance(value, dict) else types.MappingProxyType(built)
    if nested.shape is _Shape.CHILDREN and isinstance(value, list):
        return [_build_item(nested, item, failures, rebuild) for item in value]
    return _build_item(nested, value, failures, rebuild)


def _build_item(
    nested: _Nested, value: Any, failures: list[ValidationError], rebuild: bool
) -> Any:
    if nested.inner is not None:
        return _build_value(nested.inner, value, failures, rebuild)
    if not isinstance(value, dict):
        if not (nested.any_mapping and isinstance(value, Mapping)):
            return value
        value = dict(value)
    try:
        if rebuild:
            # A class can define its own ``from_dict(cls, data)``.
            return build_from_dict(nested.target, value, rebuild=True)
        return cast("type[_Buildable]", nested.target).from_dict(value)
    except ValidationError as err:
        failures.append(err)
        return value


def _nested_target(cls: type, name: str) -> _Nested | None:
    """Return how field ``name`` of ``cls`` holds nested objects, or ``None`` when it holds none."""
    stored = _stored_keys(cls).get(name)
    if stored is not None:
        # Only the message metadata is an object, and create mode has already
        # refused its key.
        return _Nested(stored, _Shape.SINGLE, True) if stored is not int else None
    field = getattr(cls, _FIELDS, {}).get(name)
    if isinstance(field, ResolvedField):
        return _annotated_target(field)
    return _descriptor_target(field)


def _descriptor_target(field: object) -> _Nested | None:
    """Return the class a value object or association descriptor names, and how the field holds it."""
    if isinstance(field, ValueObject):
        target = field.value_object_cls
        return (
            _Nested(target, _Shape.SINGLE, True) if isinstance(target, type) else None
        )
    if isinstance(field, ValueObjectList):
        item = field.content_type
        if isinstance(item, ValueObject) and isinstance(item.value_object_cls, type):
            return _Nested(item.value_object_cls, _Shape.LIST, False)
        return None
    if isinstance(field, (HasOne, HasMany)):
        target = field.to_cls
        if not isinstance(target, type):
            return None
        shape = _Shape.CHILDREN if isinstance(field, HasMany) else _Shape.SINGLE
        return _Nested(target, shape, isinstance(field, HasOne))
    return None


def _annotated_target(field: ResolvedField) -> _Nested | None:
    """Return the value object class a field's annotation names, and how the field holds it."""
    python_type = _sole_member(field._python_type)
    if _is_value_object(python_type):
        # A ``ValueObject(...)`` descriptor that the class turned into an
        # annotation keys its errors under the field name, as the descriptor does.
        metadata = getattr(field._field_info, "metadata", [])
        prefixed = any(isinstance(item, _DescriptorRefusesDict) for item in metadata)
        return _Nested(python_type, _Shape.SINGLE, prefixed, not prefixed)
    return _collection_target(python_type)


def _collection_target(python_type: Any) -> _Nested | None:
    """Return the value object class a collection holds, at any depth, and how it holds it."""
    origin = typing.get_origin(python_type)
    if origin not in (list, set, dict):
        return None
    # A set field takes a list, as the constructor does.
    shape = _Shape.MAPPING if origin is dict else _Shape.LIST
    item = _sole_member(_item_type(python_type))
    if _is_value_object(item):
        return _Nested(item, shape, False, True)
    inner = _collection_target(item)
    return None if inner is None else _Nested(inner.target, shape, False, True, inner)


def _is_value_object(python_type: Any) -> TypeGuard[type]:
    return (
        isinstance(python_type, type)
        and getattr(python_type, "element_type", None) == DomainObjects.VALUE_OBJECT
    )


def _merge_nested_error(
    errors: dict[str, list[str]],
    codes: list[str],
    name: str,
    err: ValidationError,
    prefixed: bool,
) -> None:
    """Add a nested build's messages and codes, under ``name`` when ``prefixed`` is set."""
    if prefixed or not isinstance(err.messages, dict):
        merge_field_messages(errors, flatten_field_messages(name, err.messages))
    else:
        merge_field_messages(errors, err.messages)
    codes.extend(err.codes)


def _merge_root_error(
    errors: dict[str, list[str]],
    codes: list[str],
    err: ValidationError,
    failed: set[str],
) -> None:
    """Add the constructor's messages and codes, except those on a field in ``failed``."""
    messages = (
        err.messages
        if isinstance(err.messages, dict)
        else flatten_field_messages("_entity", err.messages)
    )
    merge_field_messages(
        errors, {key: text for key, text in messages.items() if key not in failed}
    )
    codes.extend(err.codes)
