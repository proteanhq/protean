from protean import Aggregate, Domain, Event
from protean.fields import Auto, DateTime, Float, Identifier, List, String

# --8<-- [start:published_event]
# In the Order domain: event published to the broker
domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id: Auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    customer_email: String(required=True)
    items: List(required=True)
    total: Float(required=True)
    currency: String(required=True)
    placed_at: DateTime(required=True)


# --8<-- [end:published_event]

domain.init()
