"""Fixture: the module dmypy checks first, before the edit."""

from protean import Aggregate, Entity
from protean.fields import String


class Order(Aggregate):
    name = String()


class LineItem(Entity, part_of=Order):
    sku: str | None = None


order = Order(name="a")
