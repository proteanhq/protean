from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


# --8<-- [start:before]
class OrderPlaced(Event, part_of=Order):
    order_id: str
    amount: float


# --8<-- [end:before]

domain.init()
