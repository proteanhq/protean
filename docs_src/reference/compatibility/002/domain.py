# --8<-- [start:setup]
from protean import Aggregate, Domain, Event

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: str


class OrderPlacedV2(Event, part_of=Order):
    order_id: str


# --8<-- [end:setup]


# --8<-- [start:superseded_by]
class OrderPlaced(
    Event,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
    superseded_by=OrderPlacedV2,
): ...


# --8<-- [end:superseded_by]

domain.init()
