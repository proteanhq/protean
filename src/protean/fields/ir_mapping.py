"""The IR type name of a field and the IR form of its numeric bounds.

``IRBuilder`` writes the IR with these functions, and a field checks its
``min_value``, ``max_value``, ``greater_than`` and ``less_than`` with them
when it is declared, so the check and the IR agree on how each bound is
written.
"""

import datetime as _dt
import decimal
import math
import sys
import types as _types
import typing
import uuid
from enum import Enum
from typing import Any

_TYPE_MAP: dict[tuple[type, str], str] = {
    (str, "standard"): "String",
    (str, "text"): "Text",
    (str, "identifier"): "Identifier",
    (str, "status"): "Status",
    (int, "standard"): "Integer",
    (float, "standard"): "Float",
    (decimal.Decimal, "standard"): "Decimal",
    (bool, "standard"): "Boolean",
    (_dt.date, "standard"): "Date",
    (_dt.datetime, "standard"): "DateTime",
    (_dt.time, "standard"): "Time",
    (_dt.timedelta, "standard"): "Duration",
    (uuid.UUID, "standard"): "UUID",
    (bytes, "standard"): "Bytes",
}

TOO_LARGE = "is too large to write out: it has more digits than Python writes as text"


def unwrap_type(python_type: type | None) -> type | None:
    """Return the base concrete type under a ``type`` statement, a union, ``Literal`` or ``Annotated``.

    Examples:
        ``Email`` from ``type Email = Annotated[str, ...]`` -> ``str``
        ``float | None`` -> ``float``
        ``str | int | UUID`` -> ``str`` (first non-None arg)
        ``list[str]`` -> ``list[str]`` (unchanged)
        ``Literal['A','B'] | None`` -> ``str`` (first Literal arg type)
        ``Literal[1, 0.5]`` -> ``float`` (the widest of mixed numbers)
        ``Annotated[int, PlainValidator(...)]`` -> ``int``
    """
    if python_type is None:
        return None

    if isinstance(python_type, typing.TypeAliasType):
        return unwrap_type(python_type.__value__)

    # A custom field with Pydantic validators or serializers wraps its
    # concrete type in ``Annotated``. The wrapper carries that metadata.
    # ``Custom`` accepts any class. A class can carry an unrelated
    # ``__metadata__`` attribute, so the check calls ``get_origin`` and
    # never reads that attribute.
    if typing.get_origin(python_type) is typing.Annotated:
        return unwrap_type(typing.get_args(python_type)[0])

    origin = typing.get_origin(python_type)

    if origin is _types.UnionType or origin is typing.Union:
        # Python folds ``None | None`` to ``NoneType``, so a union always has
        # a member that is not None.
        args = [a for a in typing.get_args(python_type) if a is not type(None)]
        return unwrap_type(args[0])

    if origin is typing.Literal:
        return literal_type(typing.get_args(python_type))

    return python_type


def literal_type(literal_args: tuple[Any, ...]) -> type:
    """Return the type of a ``Literal``'s values.

    Mixed numbers give the widest type among them, and any other mix gives
    the type of the first value.
    """
    arg_types = {type(arg) for arg in literal_args}
    if len(arg_types) > 1 and arg_types <= {bool, int, float}:
        # A float field accepts an integer choice and an integer field
        # accepts a boolean one.
        return float if float in arg_types else int
    if literal_args:
        return type(literal_args[0])
    return str


def resolve_type_name(python_type: type | None, kind: str) -> str:
    """Return the IR type name of a Python type and field kind, else ``String``."""
    if python_type is not None:
        result = _TYPE_MAP.get((python_type, kind))
        if result:
            return result
        if kind in ("auto", "custom"):
            # A custom field over a primitive stores that primitive, because
            # ``as_dict`` returns the value unchanged. The IR names that
            # primitive type. The schema, Avro and Protobuf generators read
            # this name. Without the lookup, ``Custom(int, ...)`` is
            # persisted as an integer but published as a string. An
            # arbitrary class serializes through its own ``to_dict``, whose
            # shape the builder cannot know, so it keeps the String
            # fallback. An ``auto`` field holds a ``str``, an ``int`` or a
            # ``uuid.UUID``, each of which the lookup names.
            primitive = _TYPE_MAP.get((python_type, "standard"))
            if primitive:
                return primitive
    return "String"


def value_type_name(python_type: type | None) -> str:
    """Return the IR type name of the value a field of ``python_type`` holds.

    An Enum takes the IR type of its members' values, and any type the IR has
    no name for gives ``String``.
    """
    if isinstance(python_type, type) and issubclass(python_type, Enum):
        # Iterating a ``Flag`` skips its zero-valued and composite members.
        values = tuple(member.value for member in python_type.__members__.values())
        python_type = literal_type(values)
    return resolve_type_name(python_type, "standard")


def content_type_name(python_type: Any) -> str:
    """Return the IR ``content_type`` of a list or set item or a dict value.

    The item type is unwrapped first, so ``str | None`` gives ``String``. A
    ``dict`` item gives ``dict``. A scalar type the IR has a name for, or an
    Enum, gives that IR type name. Any other class gives its own name.
    """
    python_type = unwrap_type(python_type)
    if python_type is None:
        return "String"
    if python_type is dict:
        return "dict"
    if (python_type, "standard") in _TYPE_MAP or (
        isinstance(python_type, type) and issubclass(python_type, Enum)
    ):
        return value_type_name(python_type)
    return str(python_type.__name__)


def content_type_names(python_type: Any) -> list[str]:
    """Return the sorted, distinct IR type names of the values an item or dict value can hold.

    Each member of a union other than ``None`` gives a name, and so does each
    type of value in a ``Literal`` or an Enum.
    """
    return sorted({content_type_name(member) for member in _member_types(python_type)})


def _member_types(python_type: Any) -> list[Any]:
    if isinstance(python_type, typing.TypeAliasType):
        return _member_types(python_type.__value__)
    origin = typing.get_origin(python_type)
    args = typing.get_args(python_type)
    if origin is typing.Annotated:
        return _member_types(args[0])
    if origin is _types.UnionType or origin is typing.Union:
        members = [arg for arg in args if arg is not type(None)]
        return [each for member in members for each in _member_types(member)]
    if origin is typing.Literal:
        return [each for arg in args for each in _member_types(type(arg))]
    if isinstance(python_type, type) and issubclass(python_type, Enum):
        value_types = {type(m.value) for m in python_type.__members__.values()}
        if len(value_types) > 1:
            return list(value_types)
    return [python_type]


def ir_bound(value: Any, ir_type: str) -> Any:
    """Return a JSON-encodable form of a numeric bound.

    The bound is a ``min_value``, ``max_value``, ``greater_than`` or
    ``less_than``. JSON cannot encode a ``decimal.Decimal``. On a Decimal
    field such a bound becomes ``str(value)``, which is lossless and keeps
    trailing zeros. On any other field it becomes a number, because the JSON
    Schema generator writes those bounds as ``minimum``, ``maximum``,
    ``exclusiveMinimum`` or ``exclusiveMaximum``: an ``int``
    when it is integral on an Integer field, and a ``float`` otherwise, so
    a fractional bound on an Integer field is not rounded to an integer.
    A numeric string bound on an Integer or Float field is converted the
    same way. Every other bound comes back as is.
    """
    if isinstance(value, str) and ir_type in ("Integer", "Float"):
        try:
            value = decimal.Decimal(value)
        except decimal.InvalidOperation:
            # The schema check reports a value that is not a number.
            return value
    if not isinstance(value, decimal.Decimal):
        return value
    if ir_type == "Decimal":
        return str(value)
    if (
        ir_type == "Integer"
        and value.is_finite()
        and value == value.to_integral_value()
    ):
        return int(value)
    return float(value)


def bound_problem(value: Any, ir_type: str) -> str | None:
    """Return why the IR cannot write a numeric bound as JSON, or None.

    It rejects a NaN or infinite ``float`` or ``decimal.Decimal`` bound on any
    field, and otherwise follows the conversion ``ir_bound`` applies to an int,
    a float, a ``decimal.Decimal`` or a numeric string. It also parses a numeric string on a Decimal field,
    which ``ir_bound`` writes unchanged, so ``"Infinity"`` is rejected there.
    It returns None for a bound of any other type, such as a bool or a date.
    """
    if isinstance(value, str) and ir_type in ("Integer", "Float", "Decimal"):
        try:
            value = decimal.Decimal(value)
        except decimal.InvalidOperation:
            # The schema check reports a value that is not a number.
            return None
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else f"must be a finite number, not {value}"
    if isinstance(value, int):
        return None if _fits_int_str(value) else TOO_LARGE
    if isinstance(value, decimal.Decimal):
        return _decimal_bound_problem(value, ir_type)
    return None


def _decimal_bound_problem(value: decimal.Decimal, ir_type: str) -> str | None:
    # Checked before any comparison: comparing a signalling NaN raises.
    if not value.is_finite():
        return f"must be a finite number, not {_short(value)}"
    if ir_type == "Decimal":
        return None
    if ir_type == "Integer" and value == value.to_integral_value():
        return None if _integral_decimal_fits_str(value) else TOO_LARGE
    if math.isinf(float(value)):
        return f"{_short(value)} does not fit a float"
    return None


def _short(value: decimal.Decimal) -> str:
    # A bound written out in full can run to thousands of characters.
    text = str(value)
    return text if len(text) <= 40 else f"{value:.6E}"


def _fits_int_str(value: int) -> bool:
    try:
        str(value)
    except ValueError:
        return False
    return True


def _integral_decimal_fits_str(value: decimal.Decimal) -> bool:
    # Counts the digits from the exponent, so a bound such as ``1E+10000`` is
    # never built as an int.
    if value.is_zero():
        return True
    limit = sys.get_int_max_str_digits()
    return not limit or value.adjusted() + 1 <= limit
