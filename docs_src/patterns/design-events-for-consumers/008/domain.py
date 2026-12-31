import datetime
from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

# --8<-- [start:published_event]
# In the Order domain: event published to the broker
domain = Domain(name="Ordering")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_email: str
    items: list[Any]
    total: float
    currency: str
    placed_at: datetime.datetime


# --8<-- [end:published_event]

domain.init()
