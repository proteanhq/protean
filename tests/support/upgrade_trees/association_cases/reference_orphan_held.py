from protean import Domain
from protean.fields import HasMany, HasOne, Reference, String

d = Domain()


@d.aggregate
class Order:
    items = HasMany("Item")
    bill = HasOne("Bill")


@d.entity
class Item:
    sku = String(max_length=5)
    order = Reference(Order)


@d.entity(part_of="Gone")
class Bill:
    code = String(max_length=5)
    order = Reference("Order")
