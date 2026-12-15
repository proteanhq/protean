from protean import Aggregate, Domain, Event
from protean.fields import DateTime, Identifier, String

domain = Domain(name="Ordering")


# --8<-- [start:events]
class Order(Aggregate):
    customer_name = String(max_length=100)


class BaseOrderEvent(Event, abstract=True):
    order_id = Identifier(required=True)
    occurred_at = DateTime(required=True)


class OrderPlaced(BaseOrderEvent, Event, part_of=Order):
    customer_name = String(max_length=100)


class OrderCancelled(BaseOrderEvent, Event, part_of=Order):
    reason = String(max_length=500)


# --8<-- [end:events]

domain.init()
