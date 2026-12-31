"""The rule that a ``datetime.time`` field holds a time with no ``tzinfo``, for fields, filters and updates.

An update also refuses the text that a ``datetime.timedelta`` field refuses.
"""

import functools
import numbers
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import time
from enum import Enum
from typing import Any

from pydantic import BeforeValidator, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic.fields import FieldInfo
from pydantic_core import PydanticCustomError

from protean.exceptions import ValidationError
from protean.fields.base import AWARE_TIME_MESSAGE
from protean.fields.resolved import (
    ResolvedField,
    is_converted_instance,
    is_list_or_set_field,
    serialize_custom_value,
    whole_collection_value,
)
from protean.fields.timedelta_text import refuse_ambiguous_timedelta

_TIME_ADAPTER: TypeAdapter[time] = TypeAdapter(time)


def read_naive_time(v: Any) -> Any:
    """Return the naive ``time`` that ``v`` is or that its ISO 8601 text spells.

    Any other value Pydantic cannot read as a ``time`` is returned unchanged, so
    Pydantic reports it.

    Raises:
        PydanticCustomError: ``v`` is a ``time`` with a ``tzinfo``, text with a
            UTC offset, a number, or an object Pydantic reads as a number.
    """
    if isinstance(v, numbers.Number) and not isinstance(v, bool):
        raise _number_error()
    if not isinstance(v, time):
        try:
            read = _TIME_ADAPTER.validate_python(v)
        except PydanticValidationError:
            if _spells_offset(v):
                raise _aware_time_error() from None
            return v
        # Pydantic reads an object with ``__float__`` as seconds since midnight
        # in UTC.
        if not isinstance(v, (str, bytes)):
            raise _number_error()
        v = read
    if v.tzinfo is not None:
        raise _aware_time_error()
    return v


def _spells_offset(v: Any) -> bool:
    """Return whether ``v`` is ISO 8601 text of a ``time`` with a UTC offset."""
    # Pydantic reads no offset with seconds, and ``isoformat()`` writes one.
    try:
        text = v.decode() if isinstance(v, bytes) else v
        return isinstance(text, str) and time.fromisoformat(text).tzinfo is not None
    except ValueError:
        return False


def _aware_time_error() -> PydanticCustomError:
    return PydanticCustomError("time_with_tzinfo", AWARE_TIME_MESSAGE)


def _number_error() -> PydanticCustomError:
    return PydanticCustomError(
        "time_from_number",
        "A `time` field takes a `time` or ISO 8601 text, not a number",
    )


def naive_time_validator(info: FieldInfo) -> BeforeValidator | None:
    """Return the validator in a field's metadata that refuses an aware ``time``, if any."""
    return validator_that_applies(info, read_naive_time)


def validator_that_applies(
    info: FieldInfo, reader: Callable[[Any], Any]
) -> BeforeValidator | None:
    """Return the before-validator in a field's metadata that applies ``reader`` to the value or to each item, if any."""
    for item in info.metadata:
        if isinstance(item, BeforeValidator):
            read: Any = item.func
            # Each collection around the value wraps the reader once.
            while isinstance(read, functools.partial) and read.args:
                read = read.args[0]
            if read is reader:
                return item
    return None


def _applies(field_obj: Any, reader: Callable[[Any], Any]) -> bool:
    """Return whether the field, or the field of an embedded value object, reads its input with ``reader``."""
    # The shadow attribute of an embedded value object's field holds that field.
    source = getattr(field_obj, "field_obj", field_obj)
    # Protean's own ``_version`` field has no ``FieldInfo``.
    if not isinstance(source, ResolvedField) or source._field_info is None:
        return False
    return validator_that_applies(source._field_info, reader) is not None


def refuse_aware_time(field_obj: Any, name: str, value: Any) -> None:
    """Raise ``ValidationError`` when the field refuses an aware ``time`` and ``value`` is or holds one.

    The error names ``name``.
    """
    if _applies(field_obj, read_naive_time) and _has_aware_time(value):
        raise ValidationError({name: [AWARE_TIME_MESSAGE]})


def stored_filter_value(field_obj: Any, name: str, value: Any) -> Any:
    """Return the stored form of a filter value.

    Raises:
        ValidationError: The field refuses an aware ``time``, and the value is
            or holds one. The error names ``name``.
    """
    stored = serialize_custom_value(field_obj, value)
    refuse_aware_time(field_obj, name, stored)
    return stored


def stored_update_value(field_obj: Any, name: str, value: Any) -> Any:
    """Return the stored form of an update value, with text for a ``time`` field read as a ``time``.

    A list or a tuple for a set field gives a sorted list that holds equal items
    once, the form an ``exact`` filter compares. The items must have the field's
    item type. Text for a ``time`` item and the value of an Enum member are
    accepted too, and so is text for a ``uuid.UUID`` item. Text
    for any other item type is not converted.

    Raises:
        ValidationError: The field refuses an aware ``time``, and the value is
            or holds an aware ``time``, text with a UTC offset or a number. Or
            the field refuses ``timedelta`` text with two readings, and the value
            is or holds such text. The error names ``name``.
        OverflowError: The value for a ``timedelta`` field is or holds text with a
            negative day count, and its duration is outside the range of
            ``timedelta``.
        IncorrectUsageError: The field's serializer returns a value that does
            not fit its return annotation.
    """
    readers = (read_naive_time, refuse_ambiguous_timedelta)
    read = next((reader for reader in readers if _applies(field_obj, reader)), None)
    if read is None:
        return _stored_form_of_update(field_obj, value)
    try:
        # The items are read first, because a set is stored in the sorted order
        # of its times.
        return _stored_form_of_update(field_obj, _read_leaves(read, value))
    except PydanticCustomError as exc:
        raise ValidationError({name: [exc.message()]}) from exc


def _stored_form_of_update(field_obj: Any, value: Any) -> Any:
    source = getattr(field_obj, "field_obj", field_obj)
    # An instance of a serializer's class can itself be a list or a tuple, and it
    # is one value.
    if (
        is_list_or_set_field(source)
        and isinstance(value, (list, tuple, set, frozenset))
        and not is_converted_instance(source, value)
    ):
        return whole_collection_value(source, value)
    return serialize_custom_value(field_obj, value)


def _read_leaves(read: Callable[[Any], Any], value: Any) -> Any:
    """Return ``value`` with ``read`` applied to each value inside it, whatever the shape of the field.

    A mapping comes back as a ``dict``, and an iterable other than a tuple, a set
    or text comes back as a list.
    """
    # The reader of the field leaves a value of the wrong shape to Pydantic, such
    # as one ``time`` for a ``list[time]`` field. An update runs no Pydantic check.
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, Mapping):
        return {key: _read_leaves(read, item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_read_leaves(read, item) for item in value)
    if isinstance(value, (set, frozenset)):
        return {_read_leaves(read, item) for item in value}
    if _holds_items(value):
        return [_read_leaves(read, item) for item in value]
    return read(value)


def _has_aware_time(value: Any) -> bool:
    return any(
        isinstance(leaf, time) and leaf.tzinfo is not None for leaf in _leaves(value)
    )


def _leaves(value: Any) -> Iterator[Any]:
    """Yield each value inside nested collections, or ``value`` itself when it is no collection.

    An Enum member yields its value. An iterator is not read, because reading it
    would use up its items.
    """
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, Mapping):
        value = value.values()
    elif isinstance(value, Iterator) or not _holds_items(value):
        yield value
        return
    for item in value:
        yield from _leaves(item)


def _holds_items(value: Any) -> bool:
    return isinstance(value, Iterable) and not isinstance(
        value, (str, bytes, bytearray)
    )
