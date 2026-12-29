from decimal import Decimal

from pydantic import PlainSerializer, PlainValidator

from protean import Domain
from protean.fields import Custom

d = Domain()


class Color:
    pass


def parse(value) -> Color:
    return Color()


def dump(value) -> str:
    return "red"


@d.aggregate
class Product:
    price = Custom(Decimal, precision=5, scale=2, referenced_as="cost")
    brand = Custom(
        Color,
        validators=[PlainValidator(parse)],
        serializers=[PlainSerializer(dump)],
        referenced_as="colour",
    )
