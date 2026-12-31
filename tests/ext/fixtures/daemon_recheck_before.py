"""Fixture: the module dmypy checks first, before the edit."""

from protean import Aggregate, Entity


class Order(Aggregate):
    name: str | None = None


class LineItem(Entity, part_of=Order):
    sku: str | None = None


order = Order(name="a")
