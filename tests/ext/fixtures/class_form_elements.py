"""Fixture: the members and the constructor that each class-form element gets."""

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    Projection,
    Query,
    ValueObject,
)
from protean.fields import String, auto, field


class Customer(Aggregate):
    name: str | None = None


customer = Customer(name="Ada")
reveal_type(customer.id)
reveal_type(customer.to_dict)
customer.raise_
customer._events
Customer(nme="Ada")


class Account(Aggregate):
    number: str = auto(identifier=True)


account = Account(number="1")
reveal_type(account.id)
Account(number="1", id="extra")


class Address(Entity, part_of=Customer):
    street: str | None = None


address = Address(street="Main")
reveal_type(address.id)
Address(stret="Main")


class Parcel(Entity, part_of=Customer):
    barcode: str = auto(identifier=True)


parcel = Parcel(barcode="1")
reveal_type(parcel.id)
Parcel(barcode="1", id="extra")


class Summary(Projection):
    name: str | None = None


summary = Summary(name="Ada")
reveal_type(summary.id)
Summary(nme="Ada")


class Book(Projection):
    isbn: str = field(identifier=True, max_length=13)


book = Book(isbn="1")
reveal_type(book.id)
Book(isbn="1", id="extra")


class Listing(Projection, abstract=True):
    age: int | None = None


reveal_type(Listing.id)


class PlaceOrder(Command, part_of=Customer):
    note: str | None = None


command = PlaceOrder(note="a")
reveal_type(command.to_dict)
PlaceOrder(nte="a")


class OrderPlaced(Event, part_of=Customer):
    note: str | None = None


event = OrderPlaced(note="a")
reveal_type(event.to_dict)
OrderPlaced(nte="a")


class Money(ValueObject):
    amount: int | None = None


money = Money(amount=1)
reveal_type(money.to_dict)
Money(amont=1)


class FindOrder(Query, part_of=Summary):
    note: str | None = None


FindOrder(nte="a")


# mypy sees ``sku = String(...)`` as a constructor argument only through the plugin.
class Line(Entity, part_of=Customer):
    sku = String(required=True)


Line(sku="A1")


class LineAdded(Event, part_of=Customer):
    sku = String(required=True)


LineAdded(sku="A1")


class LineSummary(Projection):
    sku = String(required=True)


LineSummary(sku="A1")


class FindLine(Query, part_of=LineSummary):
    sku = String(required=True)


FindLine(sku="A1")
