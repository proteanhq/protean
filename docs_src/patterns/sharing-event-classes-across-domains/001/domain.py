import datetime
from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="SubsetConsumption")


# --8<-- [start:subset]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)


# Order domain publishes this
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_email: str
    items: list[Any]
    subtotal: float
    tax: float
    total: float
    currency: str
    discount_code: str | None = None
    placed_at: datetime.datetime
    ip_address: str | None = None
    user_agent: str | None = None


# Fulfillment domain only needs this
class ExternalOrderPlaced(Event, part_of=Shipment):
    order_id: OrderId
    customer_id: str
    items: list[Any]


# --8<-- [end:subset]

domain.init()
