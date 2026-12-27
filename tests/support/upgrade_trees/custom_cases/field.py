# ruff: noqa: F401
import datetime as dt
import decimal
from decimal import Decimal
from enum import Enum

import pydantic
from pydantic import (
    AfterValidator,
    BeforeValidator,
    PlainSerializer,
    PlainValidator,
    WrapSerializer,
    WrapValidator,
)

from protean import Domain
from protean.fields import Custom, List, String

d = Domain(name="shop")


class Color:
    def __init__(self, hex: str) -> None:
        self.hex = hex

    def to_dict(self) -> dict[str, str]:
        return {"hex": self.hex}


def parse_color(value: object) -> Color:
    return value if isinstance(value, Color) else Color(str(value))


def dump_color(color: Color) -> str:
    return color.hex


class Status(Enum):
    DRAFT = "draft"
    LIVE = "live"


def parse_status(value: object) -> Status:
    return Status(value)


VALIDATORS = [PlainValidator(parse_color)]


@d.value_object
class Addr:
    city = String(max_length=50)


@d.aggregate
class Shop:
    name = String(max_length=50)


@d.aggregate
class Order:
    slot = "field"


@d.entity(part_of=Order)
class LineItem:
    sku = String(max_length=50)


@d.command(part_of=Order)
class PlaceOrder:
    slot = "command"


@d.event(part_of=Order)
class OrderPlaced:
    slot = "event"


@d.query(part_of="Orders")
class FindOrder:
    slot = "query"


@d.projection
class Orders:
    order_id = String(identifier=True, max_length=50)
