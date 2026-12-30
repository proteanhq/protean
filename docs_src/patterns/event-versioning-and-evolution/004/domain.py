from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="RenameBefore")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:before]
# Before
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    name: str


# --8<-- [end:before]

domain.init()
