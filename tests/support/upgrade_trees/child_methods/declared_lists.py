"""Properties, methods and functions whose annotations say whether they give a collection."""

from finders import find_all, find_one

from protean import Aggregate, Domain, Entity
from protean.fields import HasMany

d = Domain(name="shop")


class Base(Aggregate, domain=d, abstract=True):
    @property
    def old(self) -> "list[OrderItem]":
        return []


class Order(Base, domain=d):
    items = HasMany("OrderItem")

    @property
    def stale(self) -> list["OrderItem"]:
        return []

    @property
    def head(self) -> "OrderItem":
        return self.items[0]

    def gone(self) -> set["OrderItem"]:
        return set()

    def last(self):
        return self.items[-1]


class OrderItem(Entity, domain=d, part_of=Order):
    pass


def change(order: Order, both: tuple[OrderItem, OrderItem]):
    order.remove_items(order.stale)
    order.remove_items(order.old)
    order.remove_items(order.gone())
    order.remove_items(find_all(order))
    order.remove_items(both)
    order.remove_items(order.head)
    order.remove_items(order.last())
    order.remove_items(find_one(order))
