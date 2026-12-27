# ruff: noqa: F401
from pydantic import PlainSerializer, PlainValidator
from pydantic import PlainValidator as PV

from protean import Aggregate
from protean.fields import Custom


class Color:
    pass


def parse_color(value: object) -> Color:
    return Color()


def dump_color(color: Color) -> str:
    return ""


class Product(Aggregate):
    brand = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(dump_color)],
    )
    slot = "field"


slot = "module"
