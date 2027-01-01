"""Fixture: the same module after the edit, with one wrong constructor keyword."""

from protean import Aggregate, Entity


class Order(Aggregate):
    name: str | None = None


class LineItem(Entity, part_of=Order):
    sku: str | None = None


order = Order(name="a")
other = Order(nme="b")
