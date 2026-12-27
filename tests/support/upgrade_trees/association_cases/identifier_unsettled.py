import os

from protean import Domain
from protean.fields import HasMany, Reference, String

d = Domain()

KEYED = "KEYED" in os.environ


@d.aggregate
class Order:
    code = String(identifier=KEYED, max_length=5)
    items = HasMany("Item", via="order_code")


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)


@d.aggregate
class Invoice:
    about = Reference(Order)
