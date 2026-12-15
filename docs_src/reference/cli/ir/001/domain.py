from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(default=0.0)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)


# --8<-- [start:to_ir]
domain.init()
ir = domain.to_ir()
# --8<-- [end:to_ir]
