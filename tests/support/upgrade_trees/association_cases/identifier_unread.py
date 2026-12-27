from warehouse import Stocked

from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate
class Order(Stocked):
    items = HasMany("Item")


@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)
