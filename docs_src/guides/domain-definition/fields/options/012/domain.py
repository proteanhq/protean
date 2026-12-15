from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


# --8<-- [start:renamed_from]
class Order(Aggregate):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(identifier=True)
    customer_name = String(renamed_from="name")  # single old name
    total = Float(renamed_from=["amount", "sum"])  # or a list of aliases


# --8<-- [end:renamed_from]

domain.init()
