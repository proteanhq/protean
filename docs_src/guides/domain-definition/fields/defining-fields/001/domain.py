# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import Float, HasMany, Integer, String

domain = Domain()


class LineItem(Entity, part_of="Order"):
    description: String(max_length=200, required=True)
    quantity: Integer(min_value=1, default=1)
    unit_price: Float(min_value=0)


class Order(Aggregate):
    customer_name: String(max_length=100, required=True)
    items = HasMany("LineItem")


# --8<-- [end:full]

domain.init()
