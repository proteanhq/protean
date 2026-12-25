# ruff: noqa: F401
from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()


@d.aggregate
class Order:
    items = HasMany("Item")


class Linked:
    slot = "link"


@d.entity(part_of=Order)
class Item(Linked):
    sku = String(max_length=5)
