from protean import Domain
from protean.fields import Identifier, String

domain = Domain(name="Shop")


@domain.aggregate
class Order:
    name = String()


@domain.event(part_of=Order, published=True, version=1)
class Placed:
    account_id = Identifier()
    qty = String()
