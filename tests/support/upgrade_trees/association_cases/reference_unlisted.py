from protean import Domain
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Order:
    name = String()


@d.entity(part_of=Order)
class Item:
    order = Reference(Order)
