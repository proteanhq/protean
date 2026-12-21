import datetime
import decimal
from enum import Enum
from typing import Any

from protean import Aggregate
from protean.fields import Identifier, field


class Color(Enum):
    RED = "RED"
    BLUE = "BLUE"


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


T = {OrderStatus.DRAFT: [OrderStatus.PLACED]}


def make_code():
    return "X"


class Order(Aggregate):
    order_id = Identifier()
    # The customer's name.
    name: str = field(max_length=50)  # Keep this comment.
    # The next field holds a generated code.
    code: str = field(max_length=8, default_factory=make_code)
    title: str
    body: str
    amount: int
    ratio: float
    price: decimal.Decimal = field(precision=10, scale=2)
    flag: bool | None = None
    born_on: datetime.date
    placed_at: datetime.datetime
    tags: list[str]
    rows: list[dict[str, Any]]
    items: list[Any] = field(default_factory=list)
    metadata: dict[str, Any] | list[Any] = field(default_factory=dict)
    state: dict[str, Any] | list[Any]
    count: int = 0
    size: str = field(max_length=2)
    note: str = field(max_length=50, min_length=0, default="")
    nickname: str = field(max_length=20, default="anon")
    notes: str | None = field(max_length=100, default=None)
    optional_tags: list[str] = field(default_factory=list)
    color: Color = Color.RED
    status: OrderStatus = field(transitions=T, default=OrderStatus.DRAFT)
    a: int | None = field(min_value=1, default=None)
    b: int | None = field(min_value=1, default=None)
    c: int | None = field(min_value=1, default=None)
