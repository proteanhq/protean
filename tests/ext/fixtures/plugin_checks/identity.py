"""Fixture: two aggregates with the added ``id``, and a child of one of them."""

from protean import Aggregate, Entity
from protean.fields import field


class Order(Aggregate):
    name: str = field(max_length=50)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity):
    sku: str


class Customer(Aggregate):
    name: str = field(max_length=50)


def read(item: OrderItem) -> None:
    reveal_type(Order(name="a").id)
    reveal_type(item.order_id)


Order(id="o1", name="a")
