import datetime

from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:events]
class Order(Aggregate):
    customer_name: str | None = field(max_length=100, default=None)


class BaseOrderEvent(Event, abstract=True):
    order_id: str
    occurred_at: datetime.datetime


class OrderPlaced(BaseOrderEvent, Event, part_of=Order):
    customer_name: str | None = field(max_length=100, default=None)


class OrderCancelled(BaseOrderEvent, Event, part_of=Order):
    reason: str | None = field(max_length=500, default=None)


# --8<-- [end:events]

domain.init()
