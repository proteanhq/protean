from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="RenameAfter")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:after]
# After: `name` becomes `customer_name`
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str = field(renamed_from="name")


# --8<-- [end:after]

domain.init()
