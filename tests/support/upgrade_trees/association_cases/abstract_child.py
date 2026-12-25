from protean import Domain
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Order:
    name = String(max_length=5)


@d.entity(part_of=Order, abstract=True)
class Line:
    order = Reference(Order)
