from protean import Domain
from protean.fields import HasMany, Reference

d = Domain()


@d.aggregate
class Order:
    items = HasMany("Item")
    extras = HasMany("Item")


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)
