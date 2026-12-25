from bases import *

from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate
class Order(Keyed):
    items = HasMany("Item")


@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)
