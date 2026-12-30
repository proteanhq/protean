from protean import Aggregate, Domain, Event

domain = Domain(name="Ordering")


# --8<-- [start:version]
class Order(Aggregate):
    status: str | None = None


class OrderPlaced(Event, part_of=Order, version=2):
    order_id: str | None = None


class OrderShipped(Event, part_of=Order):
    __version__ = 2  # class attribute
    order_id: str | None = None


# --8<-- [end:version]

domain.init()
