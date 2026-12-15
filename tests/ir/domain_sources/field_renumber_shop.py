from protean import Aggregate, Domain, Event
from protean.fields import Identifier, Integer, String

domain = Domain(name="Shop")


class Order(Aggregate):
    name = String()


class Placed(Event, part_of=Order, version=1):
    aaa = String()
    order_id = Identifier()
    qty = Integer()
