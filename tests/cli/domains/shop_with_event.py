from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Shop")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)
