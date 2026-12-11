from protean import Domain
from protean.fields import Identifier, Integer, String

domain = Domain(name="Shop")


@domain.aggregate
class Order:
    name = String()


@domain.event(part_of=Order, version=1)
class Placed:
    aaa = String()
    order_id = Identifier()
    qty = Integer()
