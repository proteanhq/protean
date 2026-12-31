from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="OrderDesk")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    total: float | None = field(min_value=0.0, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
