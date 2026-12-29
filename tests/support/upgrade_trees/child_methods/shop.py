"""Aggregates with child lists. Each test sets the body of ``Order.take`` and of ``change``."""
# ruff: noqa: F841

from protean import Aggregate, Domain, Entity
from protean.fields import DateTime, HasMany, Integer, List, String

d = Domain(name="shop")


class Order(Aggregate, domain=d):
    items = HasMany("OrderItem")
    limit = Integer()

    def take(self, first, second):
        slot = "method"
        return self


class OrderItem(Entity, domain=d, part_of=Order):
    sku = String(max_length=20)
    quantity = Integer(default=1)
    times = List(content_type=DateTime)
    parts = HasMany("Part")


class Part(Entity, domain=d, part_of=OrderItem):
    c = Integer()


class Basket(Aggregate, domain=d):
    items = HasMany("BasketItem")


class BasketItem(Entity, domain=d, part_of=Basket):
    sku = String(max_length=20)


def next_sku() -> str:
    return "A"


def change(order: Order, a, b, obj, c, wanted: list[OrderItem], **criteria):
    slot = "code"
    return order
