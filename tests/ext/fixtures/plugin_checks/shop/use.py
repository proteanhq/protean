"""Fixture: a module that reads both ends of the link."""

from ids import CustomerId
from items import OrderItem
from orders import Order


def use(item: OrderItem, customer_id: CustomerId) -> None:
    reveal_type(item.order.order_id)
    Order(order_id=customer_id)
    item.order.order_id = customer_id
