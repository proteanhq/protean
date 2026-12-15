from protean import Aggregate, Domain, Entity
from protean.fields import DateTime, HasMany, Integer, Reference

domain = Domain(name="Ordering")


# --8<-- [start:order_item]
class OrderItem(Entity, part_of="Order"):
    quantity: Integer()
    order = Reference("Order", referenced_as="order_number")
    # Creates shadow field 'order_number' instead of 'order_id'


# --8<-- [end:order_item]


# --8<-- [start:order]
class Order(Aggregate):
    ordered_at: DateTime()
    items = HasMany(OrderItem, via="order_number")


# --8<-- [end:order]

domain.init()
