from protean import Domain
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.entity(part_of=Customer)
class Card:
    number = String()


@d.aggregate
class Order:
    card = Reference(Card)
