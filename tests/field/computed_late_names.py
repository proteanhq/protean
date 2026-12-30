"""Elements that name a value object defined below them, under postponed annotations."""

from __future__ import annotations

from decimal import Decimal

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.value_object import _value_object_from_entity
from protean.fields import ValueObject as ValueObjectField
from protean.fields import computed


class PriceChanged(Event, part_of="Product"):
    price: Money


class Shipped(Event, part_of="Product"):
    address: Address


class Line(Entity, part_of="Product"):
    price: Money
    address: Address | None = None


LineValue = _value_object_from_entity(Line)


class LineAdded(Event, part_of="Product"):
    line: LineValue


class Address(ValueObject):
    price: Money


class Parcel(Entity, part_of="Product"):
    address = ValueObjectField(Address)


ParcelValue = _value_object_from_entity(Parcel)


class ParcelSent(Event, part_of="Product"):
    parcel: ParcelValue


class Money(ValueObject):
    amount: Decimal

    @computed
    def with_tax(self) -> Decimal:
        return self.amount * 2


class Product(Aggregate):
    name: str
