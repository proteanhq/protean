from protean import Aggregate, Domain, Event
from protean.fields import Auto, DateTime, Identifier, String

domain = Domain(name="MyApp")


# --8<-- [start:published_event]
class Order(Aggregate):
    order_id: Auto(identifier=True)


class OrderShipped(Event, part_of=Order, published=True):
    order_id: Identifier(required=True)
    shipped_at: DateTime(required=True)
    tracking_number: String(max_length=50)


# --8<-- [end:published_event]

domain.init()
