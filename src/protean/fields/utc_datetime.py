"""The UTC rule of a collection field with ``datetime`` items, applied to filter and update values."""

import typing
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from typing import Any

from protean.exceptions import ValidationError
from protean.fields.resolved import ResolvedField, _sole_member
from protean.fields.spec import _is_datetime_list, _is_datetime_literal
from protean.utils import _utc_datetime


def utc_collection_value(field_obj: Any, name: str, value: Any) -> Any:
    """Return a filter or update value with each ``datetime`` in UTC, for a collection field of datetimes.

    A naive ``datetime`` is read as UTC. An Enum member whose value is a
    ``datetime`` gives that value in UTC. Text and any other item stay as they
    are, and so does the value of any other field. For the shadow attribute of
    an embedded value object's field, the real field decides.

    Raises:
        ValidationError: A ``datetime`` falls outside the supported range once
            converted to UTC. The error names ``name``.
    """
    source = getattr(field_obj, "field_obj", field_obj)
    if not isinstance(source, ResolvedField) or not _holds_datetimes(
        source._python_type
    ):
        return value
    try:
        return _in_utc(value)
    except ValueError as exc:
        raise ValidationError({name: [str(exc)]}) from exc


def _holds_datetimes(python_type: Any) -> bool:
    """Return whether the type is a list, a set or a dict whose items a field converts to UTC."""
    tp = _sole_member(python_type)
    if _is_datetime_list(tp):
        return True
    args = typing.get_args(tp)
    if typing.get_origin(tp) not in (list, set, dict) or not args:
        return False
    item = args[-1]
    # A shared item type is ``Annotated`` and carries its own UTC conversion, so
    # its choices count. The field does not convert the items of a bare
    # ``Literal[...] | None``.
    is_shared = typing.get_origin(item) is typing.Annotated
    if is_shared:
        item = typing.get_args(item)[0]
    item = _sole_member(item)
    return item is datetime or (is_shared and _is_datetime_literal(item))


def _in_utc(value: Any) -> Any:
    if isinstance(value, Enum) and isinstance(value.value, datetime):
        value = value.value
    if isinstance(value, Mapping):
        return {key: _in_utc(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_in_utc(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_in_utc(item) for item in value)
    if isinstance(value, frozenset):
        return frozenset(_in_utc(item) for item in value)
    if isinstance(value, set):
        return {_in_utc(item) for item in value}
    return _utc_datetime(value)
