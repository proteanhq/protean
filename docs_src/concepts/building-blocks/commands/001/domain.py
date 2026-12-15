from protean import Aggregate, Command, Domain
from protean.fields import Identifier

domain = Domain(name="CommandsConcept")


# --8<-- [start:versioned]
class Order(Aggregate):
    customer_id: Identifier(required=True)


class PlaceOrder(Command, part_of=Order):
    __version__ = 2

    customer_id: Identifier(required=True)


# --8<-- [end:versioned]


class CancelOrder(Command, part_of=Order):
    order_id: Identifier(required=True)


domain.init()
