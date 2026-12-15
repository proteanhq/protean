from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Reference, String

domain = Domain(name="Ordering")


# --8<-- [start:entity]
class Order(Aggregate):
    items = HasMany("OrderItem", via="order_number")


class OrderItem(Entity, part_of=Order):
    product_name: String(max_length=100)
    order = Reference(Order, referenced_as="order_number")
    # Creates shadow field named 'order_number' instead of 'order_id'


# --8<-- [end:entity]

domain.init()
