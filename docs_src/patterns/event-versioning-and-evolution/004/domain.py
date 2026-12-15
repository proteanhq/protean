from protean import Aggregate, Domain, Event
from protean.fields import Auto, Identifier, String

domain = Domain(name="RenameBefore")


class Order(Aggregate):
    order_id = Auto(identifier=True)


# --8<-- [start:before]
# Before
class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    name = String(required=True)


# --8<-- [end:before]

domain.init()
