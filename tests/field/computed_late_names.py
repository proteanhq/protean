"""Elements that name a value object defined below them, under postponed annotations."""

from __future__ import annotations

from decimal import Decimal

from protean import Aggregate, Event, ValueObject
from protean.fields import computed


class PriceChanged(Event, part_of="Product"):
    price: Money


class Money(ValueObject):
    amount: Decimal

    @computed
    def with_tax(self) -> Decimal:
        return self.amount * 2


class Product(Aggregate):
    name: str
