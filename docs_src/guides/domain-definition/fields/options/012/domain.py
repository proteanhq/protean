from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Ordering")


# --8<-- [start:renamed_from]
class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)
    # single old name
    customer_name: str | None = field(renamed_from="name", default=None)
    # or a list of aliases
    total: float | None = field(renamed_from=["amount", "sum"], default=None)


# --8<-- [end:renamed_from]

domain.init()
