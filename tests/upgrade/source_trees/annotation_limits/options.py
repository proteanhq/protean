import decimal
from enum import Enum

from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    Decimal,
    Dict,
    Float,
    Identifier,
    Integer,
    List,
    Status,
    String,
    Text,
)


class Channel(Enum):
    WEB = "web"
    PHONE = "phone"


class Refused(BaseValueObject):
    count = Integer(max_length=5)
    ratio = Float(sanitize=True)
    price = Decimal(min_length=1)
    active = Boolean(min_value=0)
    born_on = Date(precision=4)
    placed_at = DateTime(sanitize=False)
    name = String(max_value=5)
    note = Text(precision=4)
    code = Identifier(min_value=1)
    tags = List(content_type=String, sanitize=True)
    extra = Dict(min_value=1)
    channel = String(choices=Channel, pattern="x")
    state = Status(Channel, min_value=1)


class Taken(BaseValueObject):
    count = Integer(max_length=None, min_value=1)
    ratio = Float(greater_than=0.5)
    price = Decimal(max_value=5)
    name = String(max_length=5, pattern="x")
    note = Text(min_length=2, sanitize=False)
    code = Identifier(max_length=5)
    tags = List(content_type=String, max_length=3)
    extra = Dict(max_length=3)
    channel = String(max_length=5, choices=Channel)
    level = Integer(choices=(-1, 2))
    share = Float(choices=[0.5, 1.0])
    size = String(max_length=1, choices=["S", "M"])
    cost = Decimal(choices=[decimal.Decimal("1.50")])


class Order(BaseAggregate):
    state = Status(Channel, transitions={Channel.WEB: [Channel.PHONE]})
