from protean import Domain
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.command(part_of=Customer)
class Place:
    buyer = Reference(Customer)


@d.event(part_of=Customer)
class Placed:
    buyer = Reference(Customer)


@d.projection
class Placement:
    key = String(identifier=True, max_length=5)
    buyer = Reference(Customer)
