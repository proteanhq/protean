from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="EventIdentifiers")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:identifiers]
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId  # This aggregate
    customer_id: str  # Referenced aggregate
    shipping_address_id: str | None = None  # Referenced aggregate


# --8<-- [end:identifiers]

domain.init()
