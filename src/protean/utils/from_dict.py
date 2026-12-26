"""Create mode of ``from_dict``, shared by every element kind that declares fields."""

import typing
from collections.abc import Mapping
from enum import Enum
from typing import Any, NamedTuple, Protocol, TypeGuard, cast

from protean.exceptions import ValidationError
from protean.fields.association import HasMany, HasOne
from protean.fields.base import flatten_field_messages, merge_field_messages
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import ValueObject, _ValueObjectFromDict
from protean.fields.resolved import ResolvedField, _sole_member
from protean.utils import DomainObjects, _ensure_from_dict_input
from protean.utils.reflection import _FIELDS

UNDERSCORE_KEY_MESSAGE = "is an internal key, and from_dict does not take it"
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
    # The constructor keys a nested error under the field name, as in
    # ``addr.city``, for a value object descriptor and a ``HasOne`` field.
    # A ``ValueObjectList`` item's error keeps the item's own key, though an
    # aggregate's or entity's constructor keys it under the field name.
    prefixed: bool


def build_from_dict[T](cls: type[T], data: object) -> T:
    """Build ``cls`` from ``data`` through its constructor, in create mode.

    Raises:
        TypeError: ``data`` is not a dict.
        ValidationError: A key is refused, a nested object fails to build, or
            the constructor raises. One error holds every refused key and
            every failed field check. The outer class runs no ``post``
            invariant once a key or a nested build has failed.
    """
    _ensure_from_dict_input(cls, data)
    assert isinstance(data, dict)  # for the type checker, after the check above
    values = _copy_tree(data)

    errors: dict[str, list[str]] = {}
    codes: list[str] = []
    _refuse_keys(cls, values, errors)
    failed = _build_nested_values(cls, values, errors, codes)
    if not errors:
        return cls(**values)

    # The probe key makes the constructor stop at the field checks, as it stops
    # on a bad value. It then reports the root errors and builds nothing.
    # An input key of the same name keeps its own error.
    probe = set() if _PROBE_KEY in values else {_PROBE_KEY}
    try:
        cls(**{**values, _PROBE_KEY: None})
    except ValidationError as err:
        _merge_root_error(errors, codes, err, failed | probe)
    # Items of one list that fail the same check give the same message once.
    raise ValidationError(
        {key: list(dict.fromkeys(texts)) for key, texts in errors.items()},
        codes=list(dict.fromkeys(codes)),
    )


def _copy_tree(value: Any) -> Any:
    """Return ``value`` with every dict and list in it copied, and other values kept."""
    if isinstance(value, dict):
        return {key: _copy_tree(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_tree(item) for item in value]
    return value


def _refuse_keys(
    cls: type, values: dict[str, Any], errors: dict[str, list[str]]
) -> None:
    """Remove each underscore key and ``init=False`` key from ``values`` and add its error."""
    specs: Mapping[str, Any] = getattr(cls, "__protean_field_meta__", {})
    for key in list(values):
        if isinstance(key, str) and key.startswith("_"):
            message = UNDERSCORE_KEY_MESSAGE
        elif (spec := specs.get(key)) is not None and not spec.init:
            message = INIT_FALSE_KEY_MESSAGE
        else:
            continue
        del values[key]
        errors.setdefault(key, []).append(message)


def _build_nested_values(
    cls: type,
    values: dict[str, Any],
    errors: dict[str, list[str]],
    codes: list[str],
) -> set[str]:
    """Replace each nested dict in ``values`` with the object its class builds from it.

    A field with a failed nested build leaves ``values``, and its errors go into
    ``errors`` and ``codes``. Returns the names of those fields.
    """
    failed: set[str] = set()
    for name in list(values):
        nested = _nested_target(cls, name)
        if nested is None:
            continue
        failures: list[ValidationError] = []
        built = _build_value(nested, values[name], failures)
        if not failures:
            values[name] = built
            continue
        del values[name]
        failed.add(name)
        for err in failures:
            _merge_nested_error(errors, codes, name, err, nested.prefixed)
    return failed


def _build_value(nested: _Nested, value: Any, failures: list[ValidationError]) -> Any:
    """Return ``value`` with each nested dict built, adding each build's error to ``failures``."""
    if nested.shape in (_Shape.LIST, _Shape.CHILDREN) and isinstance(value, list):
        return [_build_item(nested.target, item, failures) for item in value]
    if nested.shape is _Shape.MAPPING and isinstance(value, dict):
        return {
            key: _build_item(nested.target, item, failures)
            for key, item in value.items()
        }
    if nested.shape in (_Shape.SINGLE, _Shape.CHILDREN):
        return _build_item(nested.target, value, failures)
    return value


def _build_item(target: type, value: Any, failures: list[ValidationError]) -> Any:
    if not isinstance(value, dict):
        return value
    try:
        return cast("type[_Buildable]", target).from_dict(value)
    except ValidationError as err:
        failures.append(err)
        return value


def _nested_target(cls: type, name: str) -> _Nested | None:
    """Return how field ``name`` of ``cls`` holds nested objects, or ``None`` when it holds none."""
    field = getattr(cls, _FIELDS, {}).get(name)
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
    if isinstance(field, ResolvedField):
        return _annotated_target(field)
    return None


def _annotated_target(field: ResolvedField) -> _Nested | None:
    """Return the value object class a field's annotation names, and how the field holds it."""
    python_type = _sole_member(field._python_type)
    if _is_value_object(python_type):
        # A ``ValueObject(...)`` descriptor that the class turned into an
        # annotation keys its errors under the field name, as the descriptor does.
        metadata = getattr(field._field_info, "metadata", [])
        prefixed = any(isinstance(item, _ValueObjectFromDict) for item in metadata)
        return _Nested(python_type, _Shape.SINGLE, prefixed)
    origin = typing.get_origin(python_type)
    item = _sole_member(field.content_type)
    # A set field takes a list, as the constructor does.
    if origin in (list, set) and _is_value_object(item):
        return _Nested(item, _Shape.LIST, False)
    if origin is dict and _is_value_object(item):
        return _Nested(item, _Shape.MAPPING, False)
    return None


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
