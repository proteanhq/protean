from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="OrderEventsAfter")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:after]
# After: added discount_code and channel (both sort before order_id, so
# `protean ir diff` asks for a __version__ bump)
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float
    discount_code: str | None = None  # New, optional
    channel: str = "web"  # New, with sensible default


# --8<-- [end:after]


# --8<-- [start:new_type]
# New business operation: gift wrapping
class OrderGiftWrapped(Event, part_of=Order):
    order_id: OrderId
    wrapping_style: str
    gift_message: str | None = None


# --8<-- [end:new_type]

domain.init()
