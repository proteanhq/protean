# ruff: noqa: I001
import datetime as dt
import decimal
from decimal import Decimal
from enum import Enum
from uuid import UUID

from protean import Aggregate, Event, ValueObject
from protean.fields import field, timestamp

from shop.colors import Color, Size, dump_color, parse_color


class Status(Enum):
    DRAFT = "draft"
    LIVE = "live"


class Addr(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Product(Aggregate):
    name: str = field(max_length=50)
    brand: Color = field(converter=parse_color, serializer=dump_color)
    trim: Color = field(converter=parse_color, serializer=dump_color)
    lining: Color = field(converter=parse_color, serializer=dump_color, frozen=True)
    price: Decimal | None = field(precision=5, scale=2, default=None)  # in euros
    cost: decimal.Decimal | None = field(precision=5, scale=2, default=None)
    status: Status = Status.DRAFT
    size: Size = Size.SMALL
    weight: float | None = field(min_value=0, default=None)
    label: str = field(sanitize=False, max_length=10, default="#fff")
    count: int
    supplier: UUID | None = None
    lead_time: dt.timedelta | None = None
    seen_at: dt.datetime = timestamp(on="save")
    origin: Addr | None = field(deprecated={"since": "0.18"}, default=None)


class ProductMoved(Event, part_of=Product):
    origin: Addr | None = field(deprecated={"since": "0.18"}, default=None)


class Ticket(Aggregate):
    number: UUID = field(identifier=True)
