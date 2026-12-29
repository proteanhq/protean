from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain(name="OrderDesk")


class Order(Aggregate):
    customer_id: str
    total: float | None = field(min_value=0.0, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str
