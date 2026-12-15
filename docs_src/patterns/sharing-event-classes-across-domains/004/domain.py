# --8<-- [start:shared_kernel]
# shared_kernel/events.py -- intentionally shared
from protean import Event
from protean.fields import Float, Identifier, List


class OrderPlacedEvent(Event):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(required=True)
    total: Float(required=True)


# --8<-- [end:shared_kernel]
