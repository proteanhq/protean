# ruff: noqa: I001
import datetime as dt
import decimal
from decimal import Decimal
from enum import Enum
from uuid import UUID

from protean.fields import Custom, String
from pydantic import PlainSerializer, PlainValidator
from pydantic import PlainValidator as Parse

from shop.colors import Color, Size, dump_color, parse_color
from shop.domain import shop


class Status(Enum):
    DRAFT = "draft"
    LIVE = "live"


@shop.value_object
class Addr:
    city = String(max_length=50)


@shop.aggregate
class Product:
    name = String(max_length=50, required=True)
    brand: Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(dump_color, return_type=str)],
        required=True,
    )
    trim = Custom(
        Color,
        validators=(Parse(parse_color),),
        serializers=(PlainSerializer(dump_color),),
        required=True,
    )
    lining: Color = Custom(
        python_type=Color,
        frozen=True,
        serializers=[PlainSerializer(dump_color)],
        validators=[PlainValidator(parse_color)],
        required=True,
    )
    price: Custom(Decimal, precision=5, scale=2)  # in euros
    cost: Custom(decimal.Decimal, precision=5, scale=2)
    status = Custom(Status, default="draft")
    size: Size = Custom(Size, default=Size.SMALL)
    weight = Custom(float, validators=[], serializers=(), min_value=0)
    label = Custom(str, max_length=10, default="#fff")
    count: int = Custom(int, required=True)
    supplier = Custom(UUID)
    lead_time = Custom(dt.timedelta)
    seen_at = Custom(dt.datetime, auto_now=True)
    origin = Custom(Addr, deprecated={"since": "0.18"})


@shop.event(part_of=Product)
class ProductMoved:
    origin = Custom(Addr, deprecated={"since": "0.18"})


@shop.aggregate
class Ticket:
    number: UUID = Custom(UUID, identifier=True)
