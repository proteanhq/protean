"""An event that reads legacy payloads leniently.

`OrderPlaced` dropped its `coupon_code` field. Stored payloads still carry it,
and `lenient=True` lets them load without it.
"""

# --8<-- [start:lenient]
from protean import Aggregate, Domain, Event
from protean.fields import Identifier, Integer

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order, lenient=True):
    order_id = Identifier(identifier=True)
    amount = Integer(required=True)


# --8<-- [end:lenient]

domain.init()
