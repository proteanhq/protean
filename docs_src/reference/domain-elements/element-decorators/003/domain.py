from protean import Aggregate, Domain, Event
from protean.fields import String

domain = Domain(name="Ordering")


# --8<-- [start:version]
class Order(Aggregate):
    status = String()


class OrderPlaced(Event, part_of=Order, version=2):
    order_id = String()


class OrderShipped(Event, part_of=Order):
    __version__ = 2  # class attribute
    order_id = String()


# --8<-- [end:version]

domain.init()
