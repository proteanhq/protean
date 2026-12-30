from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="OrderEventsBefore")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:before]
# Before: original event
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float


# --8<-- [end:before]

domain.init()
