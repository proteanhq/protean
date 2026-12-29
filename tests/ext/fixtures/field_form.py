"""Fixture: one field of each type in the annotation form, read on an instance.

``# R: <type>`` marks a ``reveal_type`` call and the type it shows, with no module
path. A line that ends in ``# E`` is one a type checker must report. pyright, mypy
with no plugin and mypy with the plugin each read this file.
"""

import datetime
import decimal
import uuid
from enum import Enum
from typing import Any

from protean import Aggregate, Entity, ValueObject
from protean.fields import field


class Status(Enum):
    DRAFT = "draft"
    SENT = "sent"


class Color:
    def __init__(self, name: str) -> None:
        self.name = name

    @classmethod
    def parse(cls, name: str) -> "Color":
        return cls(name)


def dump_color(color: Color) -> str:
    return color.name


class Address(ValueObject):
    city: str


class Item(Entity):
    sku: str


class Label(Entity):
    text: str


class Order(Aggregate):
    number: str = field(identifier=True, max_length=36)

    text: str
    whole: int
    real: float
    exact: decimal.Decimal
    flag: bool
    day: datetime.date
    moment: datetime.datetime
    token: uuid.UUID
    status: Status
    address: Address
    color: Color = field(
        converter=Color.parse,
        serializer=dump_color,
        default_factory=lambda: Color("red"),
    )

    sized: str = field(max_length=50)
    bounded: int = field(min_value=1)

    maybe_text: str | None = None
    maybe_whole: int | None = None
    maybe_real: float | None = None
    maybe_exact: decimal.Decimal | None = None
    maybe_flag: bool | None = None
    maybe_day: datetime.date | None = None
    maybe_moment: datetime.datetime | None = None
    maybe_status: Status | None = None
    maybe_address: Address | None = None
    maybe_color: Color | None = field(
        converter=Color.parse, serializer=dump_color, default=None
    )
    maybe_sized: str | None = field(max_length=50, default=None)

    text_default: str = "hello"
    whole_default: int = 0
    real_default: float = 0.0
    flag_default: bool = False
    status_default: Status = field(
        default=Status.DRAFT, transitions={Status.DRAFT: [Status.SENT]}
    )

    texts: list[str] = field(default_factory=list)
    wholes: list[int] = field(default_factory=list)
    anything: list[Any] = field(default_factory=list)
    unique: set[str] = field(default_factory=set)
    mapping: dict[str, Any] = field(default_factory=dict)
    addresses: list[Address] = field(default_factory=list)

    label: Label | None = None
    items: list[Item] = field(default_factory=list)


order = Order(
    number="o-1",
    text="a",
    whole=1,
    real=1.5,
    exact=decimal.Decimal("1.5"),
    flag=True,
    day=datetime.date(2026, 1, 1),
    moment=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
    token=uuid.uuid4(),
    status=Status.DRAFT,
    address=Address(city="Oslo"),
    sized="a",
    bounded=1,
)

reveal_type(order.number)  # R: str

reveal_type(order.text)  # R: str
reveal_type(order.whole)  # R: int
reveal_type(order.real)  # R: float
reveal_type(order.exact)  # R: Decimal
reveal_type(order.flag)  # R: bool
reveal_type(order.day)  # R: date
reveal_type(order.moment)  # R: datetime
reveal_type(order.token)  # R: UUID
reveal_type(order.status)  # R: Status
reveal_type(order.address)  # R: Address
reveal_type(order.address.city)  # R: str
reveal_type(order.color)  # R: Color
reveal_type(order.sized)  # R: str
reveal_type(order.bounded)  # R: int

reveal_type(order.maybe_text)  # R: str | None
reveal_type(order.maybe_whole)  # R: int | None
reveal_type(order.maybe_real)  # R: float | None
reveal_type(order.maybe_exact)  # R: Decimal | None
reveal_type(order.maybe_flag)  # R: bool | None
reveal_type(order.maybe_day)  # R: date | None
reveal_type(order.maybe_moment)  # R: datetime | None
reveal_type(order.maybe_status)  # R: Status | None
reveal_type(order.maybe_address)  # R: Address | None
reveal_type(order.maybe_color)  # R: Color | None
reveal_type(order.maybe_sized)  # R: str | None

reveal_type(order.text_default)  # R: str
reveal_type(order.whole_default)  # R: int
reveal_type(order.real_default)  # R: float
reveal_type(order.flag_default)  # R: bool
reveal_type(order.status_default)  # R: Status

reveal_type(order.texts)  # R: list[str]
reveal_type(order.wholes)  # R: list[int]
reveal_type(order.anything)  # R: list[Any]
reveal_type(order.unique)  # R: set[str]
reveal_type(order.mapping)  # R: dict[str, Any]
reveal_type(order.addresses)  # R: list[Address]

reveal_type(order.label)  # R: Label | None
reveal_type(order.items)  # R: list[Item]


class Note(Aggregate):
    title: str
    size: int = field(min_value=1)
    body: str | None = None
    page: int = 1


Note(title="a", size=1)
Note(title="a", size=1, body=None, page=2)
Note(size=1)  # E
Note(title="a")  # E
Note(title=None, size=1)  # E
Note(title="a", size=1, page=None)  # E
