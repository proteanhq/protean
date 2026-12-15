from protean import Aggregate, Domain, Event
from protean.fields import Auto, Identifier, String

domain = Domain(name="ThinEvents")


class Order(Aggregate, fact_events=True):
    order_id: Auto(identifier=True)
    status: String(default="draft")


# --8<-- [start:internal_trigger]
# Internal trigger -- no external consumers
class OrderProjectionStale(Event, part_of=Order):
    order_id: Identifier(required=True)


# --8<-- [end:internal_trigger]


# --8<-- [start:thin_delta]
# Thin delta event for specific consumers
class OrderCancelled(Event, part_of=Order):
    order_id: Identifier(required=True)
    reason: String(required=True)
    # Consumers that need full order state use the OrderFactEvent instead


# --8<-- [end:thin_delta]

domain.init()
