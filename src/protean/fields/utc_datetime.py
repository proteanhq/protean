"""The UTC rule of a collection field with ``datetime`` items, applied to filter and update values."""

import functools
import typing
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import AfterValidator

from protean.exceptions import ValidationError
from protean.fields.resolved import ResolvedField, _sole_member
from protean.fields.spec import _parse_utc_datetime
from protean.utils import _utc_datetime, _utc_datetime_each


def utc_collection_value(field_obj: Any, name: str, value: Any) -> Any:
    """Return a filter or update value with each ``datetime`` in UTC, for a collection field that converts its items.

    A naive ``datetime`` is read as UTC. An Enum member whose value is a
    ``datetime`` gives that value in UTC. Text inside a collection is parsed as
    the field parses it. Text that spells no ``datetime``, text outside a
    collection and any other item stay as they are, and so does the value of any
    other field. For the shadow attribute of an embedded value object's field,
    the real field decides.

    Raises:
        ValidationError: A ``datetime`` falls outside the supported range once
            converted to UTC. The error names ``name``.
    """
    source = getattr(field_obj, "field_obj", field_obj)
    # Protean's own ``_version`` field has no ``FieldInfo``.
    if (
        not isinstance(source, ResolvedField)
        or source._field_info is None
        or not _converts_items(source)
    ):
        return value
    try:
        return _in_utc(value)
    except ValueError as exc:
        raise ValidationError({name: [str(exc)]}) from exc


def _converts_items(source: ResolvedField) -> bool:
    """Return whether the field is a list, a set or a dict that converts each ``datetime`` item to UTC."""
    tp = _sole_member(source._python_type)
    args = typing.get_args(tp)
    if typing.get_origin(tp) not in (list, set, dict) or not args:
        return False
    # The declared type is not enough. A field that a plain mixin annotates
    # without ``field()`` has the same type and keeps each item as given. A
    # shared item type carries the validator on the item.
    metadata = [*source._field_info.metadata, *getattr(args[-1], "__metadata__", ())]
    return any(
        isinstance(entry, AfterValidator) and _is_utc_converter(entry.func)
        for entry in metadata
    )


def _is_utc_converter(func: Any) -> bool:
    # ``_datetime_reader`` wraps ``_utc_datetime`` once for each collection
    # around the ``datetime``. A list with no ``None`` items holds
    # ``_utc_datetime_each`` unwrapped.
    while isinstance(func, functools.partial) and func.args:
        func = func.args[0]
    return func is _utc_datetime or func is _utc_datetime_each


def _in_utc(value: Any) -> Any:
    if isinstance(value, Enum) and isinstance(value.value, datetime):
        value = value.value
    if isinstance(value, Mapping):
        return {key: _item_in_utc(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_item_in_utc(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_item_in_utc(item) for item in value)
    if isinstance(value, frozenset):
        return frozenset(_item_in_utc(item) for item in value)
    if isinstance(value, set):
        return {_item_in_utc(item) for item in value}
    return _utc_datetime(value)


def _item_in_utc(item: Any) -> Any:
    return _parse_utc_datetime(item) if isinstance(item, str) else _in_utc(item)
