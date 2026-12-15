from protean import Aggregate, Domain, Event
from protean.fields import Auto, Float, Identifier, List, String

domain = Domain(name="OrderEventsAfter")


class Order(Aggregate):
    order_id: Auto(identifier=True)


# --8<-- [start:after]
# After: added discount_code and channel (both sort before order_id, so
# `protean ir diff` asks for a __version__ bump)
class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(required=True)
    total: Float(required=True)
    discount_code: String(default=None)  # New, optional
    channel: String(default="web")  # New, with sensible default


# --8<-- [end:after]


# --8<-- [start:new_type]
# New business operation: gift wrapping
class OrderGiftWrapped(Event, part_of=Order):
    order_id: Identifier(required=True)
    wrapping_style: String(required=True)
    gift_message: String()


# --8<-- [end:new_type]

domain.init()
