"""Fixture: the classes that get no added ``id``, and those that inherit one."""

import datetime

from protean import Aggregate, Command, Entity, Projection, fields
from protean.fields import auto, field, timestamp
from protean.fields import field as option


class Order(Aggregate):
    name: str = field(max_length=50)


class RushOrder(Order):
    fee: int = 0


class Line(Entity):
    sku: str


class Card(Projection):
    title: str


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str = field(max_length=50)


class Base(Aggregate, abstract=True):
    name: str = field(max_length=50)


class Invoice(Base):
    id: int = field(identifier=True)


class Numbered(Aggregate):
    id: int


def make_label(*, identifier: bool) -> str:
    return "main" if identifier else ""


# ``identifier`` is an argument of the helper here, so the class has an added ``id``.
class Shelf(Aggregate):
    label: str = make_label(identifier=True)


# Each way to write a field function marks the identifier.
class Parcel(Aggregate):
    code: str = fields.field(identifier=True)


class Crate(Aggregate):
    code: str = option(identifier=True)


class Reading(Aggregate):
    taken_at: datetime.datetime = timestamp(on="create", identifier=True)


class PlaceOrder(Command):
    name: str


Order(name="a")
Order(id="o1", name="a")  # N: call-arg
Order(id=1, name="a")  # P: arg-type  # N: call-arg
RushOrder(id="o1", name="a")  # N: call-arg
Line(id="l1", sku="s")  # N: call-arg
Card(id="c1", title="t")  # N: call-arg
reveal_type(Order(name="a").id)  # R: str  # N: attr-defined
reveal_type(RushOrder(name="a").id)  # R: str  # N: attr-defined

Customer(name="a").id  # E: attr-defined
Customer(name="a", id="x")  # E: call-arg
PlaceOrder(name="a", id="x")  # E: call-arg
Invoice(id=1, name="a")
reveal_type(Invoice(id=1, name="a").id)  # R: int
reveal_type(Shelf().id)  # R: str  # N: attr-defined
Parcel(code="a").id  # E: attr-defined
Crate(code="a").id  # E: attr-defined
Reading().id  # E: attr-defined
Numbered()  # E: call-arg
reveal_type(Numbered(id=1).id)  # R: int


def read_id(base: Base) -> None:
    base.id  # N: attr-defined
