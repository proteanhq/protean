import datetime

from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="MyApp")


# --8<-- [start:published_event]
class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderShipped(Event, part_of=Order, published=True):
    order_id: str
    shipped_at: datetime.datetime
    tracking_number: str | None = field(max_length=50, default=None)


# --8<-- [end:published_event]

domain.init()
