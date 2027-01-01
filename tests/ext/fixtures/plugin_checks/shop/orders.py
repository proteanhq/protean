"""Fixture: a parent aggregate in its own file."""

from ids import OrderId
from items import OrderItem

from protean import Aggregate
from protean.fields import auto, field


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list["OrderItem"] = field(default_factory=list)
