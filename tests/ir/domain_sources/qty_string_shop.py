from protean import Aggregate, Domain, Event
from protean.fields import Identifier, String

domain = Domain(name="Shop")


class Order(Aggregate):
    name = String()


class Placed(Event, part_of=Order, published=True, version=1):
    account_id = Identifier()
    qty = String()
