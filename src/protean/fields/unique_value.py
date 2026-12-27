"""The text and the digest that decide whether two unique value objects are equal."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from protean.exceptions import ValidationError
from protean.fields.base import _FieldValidatorError
from protean.fields.canonical_json import canonical_json
from protean.fields.resolved import PLAIN_DECIMALS, json_form
from protean.utils.reflection import _FIELDS

DIGEST_LENGTH = 64

_NON_FINITE = "holds NaN or infinity, which a unique field cannot store"


@contextmanager
def plain_decimals() -> Iterator[None]:
    """Make ``json_form`` write each ``Decimal`` as plain digits inside the block.

    ``json_form`` then raises ``ValueError`` for a ``Decimal`` that is NaN or
    infinite.
    """
    token = PLAIN_DECIMALS.set(True)
    try:
        yield
    finally:
        PLAIN_DECIMALS.reset(token)


def unique_text(value: Any) -> str:
    """Return the text that is the same for equal unique values.

    It is the RFC 8785 canonical JSON text of ``json_form(value)``, with each
    ``Decimal`` in plain digits, without an exponent or trailing zeros.

    Raises:
        ValueError: ``value`` holds NaN or infinity.
        TypeError: The JSON form of ``value`` holds an object outside JSON.
    """
    with plain_decimals():
        return canonical_json(json_form(value))


def unique_digest(value: Any) -> str:
    """Return the SHA-256 hex digest of ``unique_text(value)``.

    Raises:
        ValueError: ``value`` holds NaN or infinity.
        TypeError: The JSON form of ``value`` holds an object outside JSON.
    """
    encoded = unique_text(value).encode("utf-8", "surrogatepass")
    return hashlib.sha256(encoded).hexdigest()


@contextmanager
def refusing_non_finite(field_name: str) -> Iterator[None]:
    """Raise a ``ValueError`` from the block as a ``ValidationError`` keyed by ``field_name``."""
    try:
        yield
    except ValueError as exc:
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
    except ValueError as exc:
        raise _FieldValidatorError(_NON_FINITE, []) from exc
    return value


def _check_finite(value: Any) -> None:
    """Raise ``ValueError`` when ``value`` holds NaN or infinity at any depth."""
    try:
        unique_text(value)
    except TypeError:
        # The text stops at the first object that JSON cannot write, such as a
        # ``Custom`` type with no ``to_dict()``. Each part is checked alone.
        for part in _parts(value):
            _check_finite(part)


def _parts(value: Any) -> list[Any]:
    """Return the values that ``value`` holds directly, or an empty list for a single value."""
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return [getattr(value, name) for name in getattr(value, _FIELDS, {})]
