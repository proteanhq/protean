from protean import Domain
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=5)


class AbsentBase:
    absent_buyer = Reference(Customer)


class UnknownBase:
    unknown_buyer = Reference(Customer)


@d.entity
class AbsentItem(AbsentBase):
    sku = String(max_length=5)


@d.entity(part_of="Gone")
class UnknownItem(UnknownBase):
    sku = String(max_length=5)
