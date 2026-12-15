from protean import Aggregate, Domain, Event
from protean.fields import Auto, Identifier, String

domain = Domain(name="RenameAfter")


class Order(Aggregate):
    order_id = Auto(identifier=True)


# --8<-- [start:after]
# After: `name` becomes `customer_name`
class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    customer_name = String(required=True, renamed_from="name")


# --8<-- [end:after]

domain.init()
