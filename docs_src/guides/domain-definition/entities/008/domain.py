from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Integer, String

domain = Domain()


# --8<-- [start:automatic_reference]
class Order(Aggregate):
    number: String(max_length=20)
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_name: String(max_length=100)
    quantity: Integer()
    # Automatically gets: order = Reference(Order)
    # Automatically gets: order_id, a shadow field holding the order's id


# --8<-- [end:automatic_reference]

domain.init()
