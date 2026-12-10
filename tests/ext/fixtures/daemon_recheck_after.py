"""Fixture: the same module after the edit, with one wrong constructor keyword."""

from protean import Aggregate, Entity
from protean.fields import String


class Order(Aggregate):
    name = String()


class LineItem(Entity, part_of=Order):
    sku = String()


order = Order(name="a")
other = Order(nme="b")
