from protean import Aggregate, Domain, Event
from protean.fields import Auto, Float, Identifier, List

domain = Domain(name="OrderEventsBefore")


class Order(Aggregate):
    order_id: Auto(identifier=True)


# --8<-- [start:before]
# Before: original event
class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(required=True)
    total: Float(required=True)


# --8<-- [end:before]

domain.init()
