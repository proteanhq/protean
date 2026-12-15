from protean import Aggregate, Command, Domain
from protean.fields import Identifier, String

domain = Domain(name="Ordering")


# --8<-- [start:place_order]
class Order(Aggregate):
    status = String()


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(required=True)


# --8<-- [end:place_order]

domain.init()
