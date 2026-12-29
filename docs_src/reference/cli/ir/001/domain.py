from protean import Aggregate, Domain, Event

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: str
    total: float = 0.0


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str


# --8<-- [start:to_ir]
domain.init()
ir = domain.to_ir()
# --8<-- [end:to_ir]
