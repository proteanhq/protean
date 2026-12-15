from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


# --8<-- [start:before]
class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    amount = Float(required=True)


# --8<-- [end:before]

domain.init()
