"""The Ordering domain at its original v1 shape.

This is the baseline the rest of the "Evolving events over time" guide evolves
away from. `OrderPlaced` is at its implicit version 1.
"""

# --8<-- [start:v1]
from protean import Aggregate, Domain, Event
from protean.fields import Identifier, Integer, String

domain = Domain(name="Ordering")


class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)
    amount = Integer(required=True)
    customer_name = String(required=True)


# --8<-- [end:v1]

domain.init()
