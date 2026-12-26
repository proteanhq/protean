from protean import Domain
from protean.fields import HasMany, String

slot = "imported"

d = Domain()


@d.aggregate
class Order(Shared):  # noqa: F821
    items = HasMany("Item")


@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)
