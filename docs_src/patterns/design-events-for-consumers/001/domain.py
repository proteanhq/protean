import datetime
from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="DeltaEvents")


# --8<-- [start:delta_events]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_name: str
    customer_email: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_email: str
    tracking_number: str
    carrier: str
    shipped_at: datetime.datetime


class OrderItemAdded(Event, part_of=Order):
    order_id: OrderId
    product_id: str
    product_name: str
    quantity: int
    unit_price: float
    new_total: float


# --8<-- [end:delta_events]

domain.init()
