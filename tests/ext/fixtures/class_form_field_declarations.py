"""Fixture: class-form elements whose annotations and ``field()`` calls state the constructor.

A line that ends in ``# E`` is one a type checker must report, and no other line
gives an error. ``# R: <type>`` marks a ``reveal_type`` call and the type it shows.
pyright, mypy with no plugin and mypy with the plugin each read this file.
"""

import datetime
import decimal
import sys
import uuid
from enum import Enum

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.fields import auto, computed, field, timestamp


class MyAggregate(Aggregate):
    name: str = field(max_length=50)
    note: str | None = None


MyAggregate(name="a")
MyAggregate(name="a", note=None)
MyAggregate(note="x")  # E
MyAggregate(name=None)  # E
MyAggregate("a")  # E
reveal_type(MyAggregate(name="a").name)  # R: str


class MyEntity(Entity):
    name: str = field(max_length=50)
    note: str | None = None


MyEntity(name="a")
MyEntity(name="a", note=None)
MyEntity(note="x")  # E
MyEntity(name=None)  # E
MyEntity("a")  # E
reveal_type(MyEntity(name="a").name)  # R: str


class MyValueObject(ValueObject):
    name: str = field(max_length=50)
    note: str | None = None


MyValueObject(name="a")
MyValueObject(name="a", note=None)
MyValueObject(note="x")  # E
MyValueObject(name=None)  # E
MyValueObject("a")  # E
reveal_type(MyValueObject(name="a").name)  # R: str


class MyCommand(Command):
    name: str = field(max_length=50)
    note: str | None = None


MyCommand(name="a")
MyCommand(name="a", note=None)
MyCommand(note="x")  # E
MyCommand(name=None)  # E
MyCommand("a")  # E
reveal_type(MyCommand(name="a").name)  # R: str


class MyEvent(Event):
    name: str = field(max_length=50)
    note: str | None = None


MyEvent(name="a")
MyEvent(name="a", note=None)
MyEvent(note="x")  # E
MyEvent(name=None)  # E
MyEvent("a")  # E
reveal_type(MyEvent(name="a").name)  # R: str


class MyQuery(Query):
    name: str = field(max_length=50)
    note: str | None = None


MyQuery(name="a")
MyQuery(name="a", note=None)
MyQuery(note="x")  # E
MyQuery(name=None)  # E
MyQuery("a")  # E
reveal_type(MyQuery(name="a").name)  # R: str


class MyProjection(Projection):
    name: str = field(max_length=50)
    note: str | None = None


MyProjection(name="a")
MyProjection(name="a", note=None)
MyProjection(note="x")  # E
MyProjection(name=None)  # E
MyProjection("a")  # E
reveal_type(MyProjection(name="a").name)  # R: str


class MyProcessManager(ProcessManager):
    name: str = field(max_length=50)
    note: str | None = None


MyProcessManager(name="a")
MyProcessManager(name="a", note=None)
MyProcessManager(note="x")  # E
MyProcessManager(name=None)  # E
MyProcessManager("a")  # E
reveal_type(MyProcessManager(name="a").name)  # R: str


class OrderStatus(Enum):
    DRAFT = "draft"
    SENT = "sent"


class CouponCode:
    def __init__(self, text: str) -> None:
        self.text = text

    @classmethod
    def parse(cls, text: str) -> "CouponCode":
        return cls(text)


def dump_coupon(c: CouponCode) -> str:
    return c.text


class OrderItem(Entity):
    sku: str
    order_ref: str | None = None


class Order(Aggregate):
    name: str = field(max_length=50)
    title: str = field(default="x")
    tags: list[str] = field(default_factory=list)
    items: list["OrderItem"] = field(default_factory=list, via="order_ref")
    cache: str = field(init=False, default="")
    size: str | None = field(default=None, choices=["S", "M"])
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={OrderStatus.DRAFT: [OrderStatus.SENT]},
    )

    @computed
    def total(self) -> decimal.Decimal:
        return decimal.Decimal(len(self.items))


Order(name="a")
Order(name="a", title="y", tags=["new"], items=[OrderItem(sku="s")], size="S")
Order(name="a", cache="y")  # E
Order(name="a", tags=[1])  # E
Order(name="a", total=5)  # E
reveal_type(Order(name="a").total)  # R: Decimal


class GeneratedOrder(Aggregate):
    id: str = auto()
    name: str = field(max_length=50)
    created_at: datetime.datetime = timestamp(on="create")


GeneratedOrder(name="a")
GeneratedOrder(name="a", id="o-1")
GeneratedOrder(name="a", created_at="x")  # E
reveal_type(GeneratedOrder(name="a").created_at)  # R: datetime


class Tagged(Aggregate):
    id: uuid.UUID = auto()
    sent_at: datetime.datetime = timestamp(
        on="save",
        error_messages={"requird": "Give a time"},  # E
    )


class Coupon(ValueObject):
    code: CouponCode = field(converter=CouponCode.parse, serializer=dump_coupon)


class Ticket(Aggregate):
    status: OrderStatus = field(transitions={OrderStatus.DRAFT: [OrderStatus.SENT]})


Ticket(status=OrderStatus.DRAFT)
Ticket()  # E


class Texts(Aggregate):
    long: str = field(max_length=50, error_messages={"max_length": "Too long"})
    needed: str = field(max_length=50, error_messages={"required": "Give a name"})
    misspelled: str = field(max_length=50, error_messages={"max_lenght": "Long"})  # E


class Choices(Aggregate):
    status: str = field(choices=["draft", "sent"])
    wrong: str = field(choices=[1, 2])  # E


class Defaults(Aggregate):
    wrong_default: str = field(default=1)  # E
    wrong_factory: str = field(default_factory=list)  # E
    wrong_none: str = field(default=None)  # E


# A subclass takes its parent's fields in the constructor.
class PriorityOrder(Order):
    level: int


PriorityOrder(name="a", level=1, size=None)
PriorityOrder(level=1)  # E
PriorityOrder(name="a")  # E
PriorityOrder(name="a", level=1, cache="y")  # E


# The third position is ``level``, after the two fields of the parent.
class LevelledAggregate(MyAggregate):
    level: int


LevelledAggregate("a", None, "b")  # E


# A subclass that redeclares a required field with a default makes it optional.
class NamedOrder(Order):
    name: str = "unnamed"


NamedOrder()
NamedOrder(name=None)  # E


# Each checker reads the branch for the running Python and skips the other one.
class ConditionalOrder(Order):
    if sys.version_info >= (4,):
        tags: list[str]
        dropped: str
    else:
        name: str = "unnamed"
        level: int
        hidden: str = field(init=False, default="")


ConditionalOrder(level=1)
ConditionalOrder(name="a", level=1)
ConditionalOrder()  # E
ConditionalOrder(level=1, hidden="y")  # E
ConditionalOrder(level=1, dropped="y")  # E
