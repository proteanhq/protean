from protean import Aggregate, Domain, Event
from protean.fields import Identifier

domain = Domain(name="Shop")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)
