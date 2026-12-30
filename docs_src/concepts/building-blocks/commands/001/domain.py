from protean import Aggregate, Command, Domain

domain = Domain(name="CommandsConcept")


# --8<-- [start:versioned]
class Order(Aggregate):
    customer_id: str


class PlaceOrder(Command, part_of=Order):
    __version__ = 2

    customer_id: str


# --8<-- [end:versioned]


class CancelOrder(Command, part_of=Order):
    order_id: str


domain.init()
