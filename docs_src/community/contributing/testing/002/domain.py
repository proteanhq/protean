from protean import Aggregate, Command, Domain

domain = Domain(name="Ordering")


# --8<-- [start:place_order]
class Order(Aggregate):
    status: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str


# --8<-- [end:place_order]

domain.init()
