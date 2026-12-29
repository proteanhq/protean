"""An item whose own method stores it in an order. Each test sets the body of ``change``."""
# ruff: noqa: F841

from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, String

d = Domain(name="shop")


class Order(Aggregate, domain=d):
    items = HasMany("OrderItem")


class OrderItem(Entity, domain=d, part_of=Order):
    sku = String(max_length=20)

    def join(self, order):
        order.items.append(self)
        return self

    def join_list(self, items):
        items.append(self)

    def rename(self, sku):
        self.sku = sku
        return self


def change(order: Order, a, b):
    slot = "code"
    return order
