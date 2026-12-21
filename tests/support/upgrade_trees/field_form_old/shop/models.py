from enum import Enum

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
from shop.domain import shop


class Color(Enum):
    RED = "RED"
    BLUE = "BLUE"


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


T = {OrderStatus.DRAFT: [OrderStatus.PLACED]}


def make_code():
    return "X"


@shop.aggregate
class Order:
    order_id = Identifier()
    # The customer's name.
    name = String(max_length=50, required=True)  # Keep this comment.
    # The next field holds a generated code.
    code = String(max_length=8, default=make_code)
    title = String(required=True)
    body = Text(required=True)
    amount = Integer(required=True)
    ratio = Float(required=True)
    price = Decimal(precision=10, scale=2, required=True)
    flag = Boolean()
    born_on = Date(required=True)
    placed_at = DateTime(required=True)
    tags = List(String, required=True)
    rows = List(content_type=Dict(), required=True)
    items = List()
    metadata = Dict()
    state = Dict(required=True)
    count = Integer(required=True, default=0)
    size = String(max_length=2, required=True)
    note = String(max_length=50, default="")
    nickname = String(max_length=20, default="anon")
    notes = String(max_length=100)
    optional_tags = List(content_type=String)
    color = String(choices=Color, default="RED")
    status = Status(OrderStatus, transitions=T, default=OrderStatus.DRAFT)
    a = Integer(min_value=1)
    b: Integer(min_value=1)
    c: int = Integer(min_value=1)
