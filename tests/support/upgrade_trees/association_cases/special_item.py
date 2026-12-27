from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()


@d.aggregate
class Order:
    items = HasMany("Item")
    specials = HasMany("Special")


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)
    sku = String(max_length=5)


@d.entity(part_of=Order)
class Special(Item):
    label = String(max_length=5)
