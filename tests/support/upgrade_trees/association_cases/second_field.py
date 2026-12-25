from protean import Domain
from protean.fields import HasMany, HasOne, Reference, String

d = Domain()
MAIN = HasOne("Item")


@d.aggregate
class Order:
    items = HasMany("Item")
    slot = "second"


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)


@d.entity(part_of=Order)
class Other:
    sku = String(max_length=5)
