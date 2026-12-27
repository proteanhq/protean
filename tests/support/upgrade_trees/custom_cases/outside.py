from decimal import Decimal

import pytest
from pydantic import PlainSerializer, PlainValidator

from protean.fields import Custom
from protean.fields import Decimal as DecimalField


class Point:
    def to_dict(self) -> str:
        return "0,0"


def parse_point(value: object) -> Point:
    return Point()


def _point_field(**constraints):
    return Custom(
        Point,
        validators=[PlainValidator(parse_point)],
        serializers=[PlainSerializer(lambda p: p.to_dict(), return_type=str)],
        **constraints,
    )


FACTORIES = [
    lambda: DecimalField(),
    lambda: Custom(Decimal),
    lambda: Custom(Point),
]


@pytest.mark.parametrize(
    "factory",
    [lambda: Custom(int)],
)
def test_equality(factory):
    assert factory() is not None
