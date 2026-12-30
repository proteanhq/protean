from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="RenameAfter")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


# --8<-- [start:after]
# After: `name` becomes `customer_name`
class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_name: str = field(renamed_from="name")


# --8<-- [end:after]

domain.init()
