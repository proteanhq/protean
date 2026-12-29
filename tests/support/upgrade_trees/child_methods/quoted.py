"""Two classes called ``Order`` in one domain folder, and a quoted name that matches both."""
# ruff: noqa: F821

from protean import Aggregate, Domain, Entity
from protean.fields import HasMany

d = Domain(name="shop")


class Sales:
    class Order(Aggregate, domain=d):
        items = HasMany("SalesItem")


class Returns:
    class Order(Aggregate, domain=d):
        items = HasMany("ReturnsItem")


class SalesItem(Entity, domain=d, part_of=Sales.Order):
    pass


class ReturnsItem(Entity, domain=d, part_of=Returns.Order):
    pass


def close(order: "Order", item):
    order.remove_items(item)
