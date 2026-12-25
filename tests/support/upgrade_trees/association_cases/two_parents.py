from protean import Domain
from protean.fields import HasMany, HasOne, Reference, String

d = Domain()


@d.aggregate
class Order:
    fees = HasMany("Fee")
    shipment = HasOne("Shipment")


@d.entity(part_of=Order)
class Shipment:
    fees = HasMany("Fee")


@d.entity(part_of=Order)
class Fee:
    order = Reference(Order)
    shipment = Reference(Shipment)
    name = String(max_length=5)
