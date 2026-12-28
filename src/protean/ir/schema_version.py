"""Tell an IR older than schema v0.5.0 from a newer one, and read its nullability."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# The first schema version whose IR records ``nullable``, stored names, field
# validators and the type of a field's annotation. It never moves with ``SCHEMA_VERSION``.
STORED_FORM_VERSION = (0, 5, 0)


def parse_version_tuple(version_str: str) -> tuple[int | str, ...]:
    """Parse a version string into a comparable tuple.

    Accepts versions such as ``"0.15"``, ``"0.15.0"`` and ``"1.2.3"``.
    Non-numeric segments are kept as strings. Comparing a string segment
    with an int segment at the same position raises ``TypeError``.
    """
    parts: list[int | str] = []
    for segment in version_str.strip().split("."):
        try:
            parts.append(int(segment))
        except ValueError:
            parts.append(segment)
    return tuple(parts)


def records_stored_form(ir: Mapping[str, Any]) -> bool:
    """Return whether *ir* is at or past ``STORED_FORM_VERSION``.

    An IR with no ``ir_version``, or one that cannot be ordered, is older.
    """
    try:
        version = parse_version_tuple(str(ir.get("ir_version") or "0"))
        return version >= STORED_FORM_VERSION
    except TypeError:
        return False


def is_optional(field: Mapping[str, Any]) -> bool:
    """Return whether an older IR's field reads as one that accepts ``None``.

    Examples::

        >>> is_optional({"kind": "standard", "type": "String"})
        True
        >>> is_optional({"kind": "standard", "type": "String", "required": True})
        False
        >>> is_optional({"kind": "has_many", "target": "app.Item"})
        False
    """
    return (
        not field.get("required")
        and not field.get("identifier")
        and field.get("kind") not in {"has_many", "reference"}
    )


def with_nullable(field: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of an older IR's field, with ``nullable`` set when it is optional.

    A ``nullable`` that the field already has stays as it is.

    Examples::

        >>> with_nullable({"type": "String"})
        {'type': 'String', 'nullable': True}
        >>> with_nullable({"type": "String", "required": True})
        {'type': 'String', 'required': True}
        >>> with_nullable({"type": "String", "nullable": False})
        {'type': 'String', 'nullable': False}
    """
    if "nullable" in field or not is_optional(field):
        return dict(field)
    return {**field, "nullable": True}
