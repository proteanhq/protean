"""RFC 8785 canonical JSON text for JSON values."""

import decimal
import json
import math
from typing import Any


class NonFiniteNumberError(ValueError):
    """A number is NaN or infinite, which has no JSON text."""


def canonical_json(value: Any) -> str:
    """Return the RFC 8785 canonical JSON text of ``value``.

    ``value`` holds only ``None``, ``bool``, ``int``, ``float``, ``str``,
    ``list`` and ``dict`` with ``str`` keys. An ``int`` writes its exact digits,
    where RFC 8785 would round one above 2**53 to a double.

    Raises:
        NonFiniteNumberError: when a ``float`` is NaN or infinite.
        TypeError: when a value of another type, or a dict key that is not a
            ``str``, appears anywhere in ``value``. The message names the type.
    """
    parts: list[str] = []
    _write(value, parts)
    return "".join(parts)


def _write(value: Any, parts: list[str]) -> None:
    # ``bool`` subclasses ``int``, so it is checked first.
    if value is None:
        parts.append("null")
    elif value is True:
        parts.append("true")
    elif value is False:
        parts.append("false")
    elif isinstance(value, int):
        # ``int.__repr__`` gives the digits of an ``int`` subclass that
        # overrides ``__str__``.
        parts.append(int.__repr__(value))
    elif isinstance(value, float):
        parts.append(_number_text(value))
    elif isinstance(value, str):
        parts.append(_string_text(value))
    elif isinstance(value, list):
        parts.append("[")
        for index, item in enumerate(value):
            if index:
                parts.append(",")
            _write(item, parts)
        parts.append("]")
    elif isinstance(value, dict):
        _write_object(value, parts)
    else:
        raise TypeError(
            f"Canonical JSON cannot write a value of type {type(value).__name__}"
        )


def _write_object(value: dict[Any, Any], parts: list[str]) -> None:
    for key in value:
        if not isinstance(key, str):
            raise TypeError(
                f"Canonical JSON needs str object keys, not {type(key).__name__}"
            )
    # RFC 8785 orders keys by their UTF-16 code units. Big-endian UTF-16 bytes
    # compare in that order. ``surrogatepass`` keeps a lone surrogate sortable.
    keys = sorted(value, key=lambda k: k.encode("utf-16-be", "surrogatepass"))
    parts.append("{")
    for index, key in enumerate(keys):
        if index:
            parts.append(",")
        parts.append(_string_text(key))
        parts.append(":")
        _write(value[key], parts)
    parts.append("}")


def _string_text(value: str) -> str:
    # With ``ensure_ascii=False``, ``json.dumps`` writes the RFC 8785 escapes:
    # the short forms for ``"``, ``\\`` and ``\b \f \n \r \t``, ``\u00xx`` in
    # lowercase hex for any other control character, and every other
    # character unescaped.
    return json.dumps(value, ensure_ascii=False)


def _number_text(value: float) -> str:
    """Return ``value`` in the ECMAScript ``Number::toString`` form."""
    if math.isnan(value) or math.isinf(value):
        raise NonFiniteNumberError(f"Canonical JSON cannot write {value!r}")
    if value == 0:
        # ``-0.0`` writes ``0`` too.
        return "0"
    # ``float.__repr__`` gives the shortest digits that read back as the same
    # double, the digits ECMAScript picks. ``str()`` and ``format()`` place the
    # exponent where ECMAScript does not, as ``str(1e16)`` gives ``1e+16``.
    sign = "-" if value < 0 else ""
    _, digit_tuple, exponent = decimal.Decimal(float.__repr__(abs(value))).as_tuple()
    all_digits = "".join(map(str, digit_tuple))
    # The value is ``0.<digits> * 10**point``.
    point = len(all_digits) + int(exponent)
    return sign + _place_point(all_digits.rstrip("0"), point)


def _place_point(digits: str, point: int) -> str:
    count = len(digits)
    if count <= point <= 21:
        return digits + "0" * (point - count)
    if 0 < point <= 21:
        return f"{digits[:point]}.{digits[point:]}"
    if -6 < point <= 0:
        return f"0.{'0' * -point}{digits}"
    power = point - 1
    mantissa = digits if count == 1 else f"{digits[0]}.{digits[1:]}"
    return f"{mantissa}e{'+' if power >= 0 else '-'}{abs(power)}"
