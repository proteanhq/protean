from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier

domain = Domain(name="OrderDesk")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(min_value=0.0)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
