from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="ThinEvents")


type OrderId = str


class Order(Aggregate, fact_events=True):
    order_id: OrderId = auto(identifier=True)
    status: str = "draft"


# --8<-- [start:internal_trigger]
# Internal trigger -- no external consumers
class OrderProjectionStale(Event, part_of=Order):
    order_id: OrderId


# --8<-- [end:internal_trigger]


# --8<-- [start:thin_delta]
# Thin delta event for specific consumers
class OrderCancelled(Event, part_of=Order):
    order_id: OrderId
    reason: str
    # Consumers that need full order state use the OrderFactEvent instead


# --8<-- [end:thin_delta]

domain.init()
