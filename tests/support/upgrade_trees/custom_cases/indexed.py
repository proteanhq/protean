from pydantic import PlainSerializer, PlainValidator

from protean import Aggregate, Index
from protean.fields import Custom


class Color:
    pass


def parse_color(value: object) -> Color:
    return Color()


def dump_color(color: Color) -> str:
    return ""


class Product(Aggregate, indexes=[Index("brand")]):
    brand = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(dump_color)],
    )
