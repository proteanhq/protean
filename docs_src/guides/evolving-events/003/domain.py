"""An event that reads legacy payloads leniently.

`OrderPlaced` dropped its `coupon_code` field. Stored payloads still carry it,
and `lenient=True` lets them load without it.
"""

# --8<-- [start:lenient]
from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order, lenient=True):
    order_id: str = field(identifier=True)
    amount: int


# --8<-- [end:lenient]

domain.init()
