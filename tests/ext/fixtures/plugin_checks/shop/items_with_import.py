"""Fixture: a child entity whose file imports the parent's module."""

import orders

from protean import Entity


class OrderItem(Entity):
    sku: str

    def show(self) -> None:
        reveal_type(self.order_id)
        reveal_type(self.order)


def total(order: orders.Order) -> int:
    return len(order.items)


OrderItem(sku="s", order_id="o1")
