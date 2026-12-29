from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="EventIdentifiers")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


# --8<-- [start:identifiers]
class OrderPlaced(Event, part_of=Order):
    order_id: str  # This aggregate
    customer_id: str  # Referenced aggregate
    shipping_address_id: str | None = None  # Referenced aggregate


# --8<-- [end:identifiers]

domain.init()
