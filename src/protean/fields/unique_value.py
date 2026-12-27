"""The text and the digest that decide whether two unique value objects are equal."""

import hashlib
import math
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from enum import Enum
from typing import Any

from protean.exceptions import ValidationError
from protean.fields.base import _FieldValidatorError
from protean.fields.canonical_json import NonFiniteNumberError, canonical_json
from protean.fields.resolved import UNIQUE_FORM, ResolvedField, json_form
from protean.utils.reflection import _FIELDS

DIGEST_LENGTH = 64

_NON_FINITE = "holds NaN or infinity, which a unique field cannot store"


def unique_form(value: Any) -> Any:
    """Return the JSON form of ``value`` that equal unique values share.

    It is ``json_form(value)``, with each ``Decimal`` in plain digits, without
    an exponent or trailing zeros. A value object gives every field, also when
    its class overrides ``to_dict()``. A Pydantic model gives the JSON form of
    its ``model_dump()``.

    Raises:
        NonFiniteNumberError: ``value`` holds a ``Decimal`` that is NaN or
            infinite, or a set that holds such a ``float`` at any depth.
        TypeError: A set in ``value`` holds an object outside JSON.
    """
    token = UNIQUE_FORM.set(True)
    try:
        return json_form(value)
    finally:
        UNIQUE_FORM.reset(token)


def unique_text(value: Any) -> str:
    """Return the text that is the same for equal unique values.

    It is the RFC 8785 canonical JSON text of ``unique_form(value)``.

    Raises:
        NonFiniteNumberError: ``value`` holds NaN or infinity.
        TypeError: The JSON form of ``value`` holds an object outside JSON.
    """
    return canonical_json(unique_form(value))


def unique_digest(value: Any) -> str:
    """Return the SHA-256 hex digest of ``unique_text(value)``.

    Raises:
        NonFiniteNumberError: ``value`` holds NaN or infinity.
        TypeError: The JSON form of ``value`` holds an object outside JSON.
    """
    encoded = unique_text(value).encode("utf-8", "surrogatepass")
    return hashlib.sha256(encoded).hexdigest()


@contextmanager
def refusing_non_finite(field_name: str) -> Iterator[None]:
    """Raise a ``NonFiniteNumberError`` from the block as a ``ValidationError`` keyed by ``field_name``."""
    try:
        yield
    except NonFiniteNumberError as exc:
        raise ValidationError({field_name: [_NON_FINITE]}) from exc


def refuse_non_finite(field_name: str, value: Any) -> None:
    """Check that ``value`` holds no NaN and no infinity.

    Raises:
        ValidationError: Keyed by ``field_name``.
    """
    with refusing_non_finite(field_name):
        _check_finite(value)


def finite_value(value: Any) -> Any:
    """Return ``value`` unchanged, as a Pydantic validator of a unique field.

    Raises:
        ValueError: ``value`` holds NaN or infinity.
    """
    try:
        _check_finite(value)
    except NonFiniteNumberError as exc:
        raise _FieldValidatorError(_NON_FINITE, []) from exc
    return value


def _check_finite(value: Any) -> None:
    """Raise ``NonFiniteNumberError`` when ``value`` holds NaN or infinity at any depth."""
    # The check reads the numbers and writes no text. An ``int`` can have too
    # many digits for text, and a ``Custom`` type can have no JSON form.
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, float):
        finite = math.isfinite(value)
    elif isinstance(value, Decimal):
        # ``math.isfinite()`` reads a large ``Decimal`` as an infinite float.
        finite = value.is_finite()
    else:
        finite = True
        for part in _parts(value):
            _check_finite(part)
    if not finite:
        raise NonFiniteNumberError(f"{value} is not finite")


def _parts(value: Any) -> Iterable[Any]:
    """Return the values that ``value`` holds, or nothing for a single value."""
    if isinstance(value, dict):
        return value.values()
    if isinstance(value, (list, tuple, set, frozenset)):
        return value
    if hasattr(value, _FIELDS):
        return [
            serialized(field_obj, getattr(value, name, None))
            for name, field_obj in getattr(value, _FIELDS).items()
        ]
    if hasattr(value, "to_dict") or hasattr(value, "model_dump"):
        form = json_form(value)
        return [] if form is value else [form]
    return []


def serialized(field_obj: Any, value: Any) -> Any:
    """Return ``value`` with the output of each serializer the field declares."""
    if isinstance(field_obj, ResolvedField):
        return field_obj._serialized(value)
    return value
