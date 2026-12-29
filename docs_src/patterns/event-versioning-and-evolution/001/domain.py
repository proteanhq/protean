from typing import Any

from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="DiscountCodes")


# --8<-- [start:problem]
class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str
    discount_code: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str
    items: list[Any]
    total: float
    discount_code: str | None = None  # New field


# --8<-- [end:problem]

domain.init()
