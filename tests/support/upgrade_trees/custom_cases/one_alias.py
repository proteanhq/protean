from pydantic.functional_serializers import PlainSerializer as PS
from pydantic.functional_validators import PlainValidator as PV

from protean import Aggregate
from protean.fields import Custom


class Color:
    pass


def parse_color(value: object) -> Color:
    return Color()


def dump_color(color: Color) -> str:
    return ""


class Product(Aggregate):
    x = Custom(Color, validators=[PV(parse_color)], serializers=[PS(dump_color)])
