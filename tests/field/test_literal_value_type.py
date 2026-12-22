"""``literal_value_type`` returns the one type the values of a ``Literal`` share."""

import datetime
import decimal
import enum
import typing

import pytest

from protean.fields.resolved import literal_value_type


class Size(enum.Enum):
    SMALL = 2
    LARGE = 10


class Color(enum.Enum):
    RED = "red"


@pytest.mark.parametrize(
    "literal, expected",
    [
        (typing.Literal[1, 2], int),
        (typing.Literal[1.5, 2.5], float),
        (typing.Literal[True, False], bool),
        (typing.Literal["a", "b"], str),
        (typing.Literal[decimal.Decimal(1), decimal.Decimal(2)], decimal.Decimal),
        (typing.Literal[datetime.date(2026, 1, 1)], datetime.date),
        (typing.Literal[datetime.datetime(2026, 1, 1, 9)], datetime.datetime),
        (typing.Literal[Size.SMALL, Size.LARGE], int),
        (typing.Literal[Color.RED], str),
        (typing.Literal[Size.SMALL, 3], int),
    ],
)
def test_values_of_one_type_give_that_type(literal, expected):
    assert literal_value_type(literal) is expected


@pytest.mark.parametrize(
    "literal",
    [
        typing.Literal[True, 1],
        typing.Literal[1, "a"],
        typing.Literal[1, 1.5],
        typing.Literal[datetime.date(2026, 1, 1), datetime.datetime(2026, 1, 1, 9)],
        typing.Literal[Size.SMALL, Color.RED],
    ],
)
def test_values_of_mixed_types_give_none(literal):
    assert literal_value_type(literal) is None
