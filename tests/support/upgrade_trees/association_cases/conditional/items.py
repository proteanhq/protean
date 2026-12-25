from protean.fields import String

if True:
    from protean.fields import Reference
from shop import Order, d


@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)
    order = Reference(Order)
