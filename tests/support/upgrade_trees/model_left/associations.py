from protean import Domain
from protean.fields import HasMany, HasOne, Reference, String

d = Domain()


@d.aggregate
class Order:
    name = String(referenced_as="full_name")
    lines = HasMany("OrderItem", referenced_as="order_ref")
    note = HasOne("Note", referenced_as="order_ref")


@d.entity(part_of=Order)
class OrderItem:
    order = Reference(Order, referenced_as="order_ref")


@d.entity(part_of=Order)
class Note:
    sheet = Reference(Order, referenced_as="order_ref")
