from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


# --8<-- [start:shipment]
class Address(ValueObject):
    street: String(max_length=100)
    city: String(max_length=50)


class Shipment(Aggregate):
    carrier: String(max_length=50)
    destination: ValueObjectField(Address)


# --8<-- [end:shipment]

domain.init()
context = domain.domain_context()
context.push()

shipments = domain.repository_for(Shipment)
for carrier, city in (("DHL", "Pune"), ("UPS", "Mumbai"), ("FedEx", "Puri")):
    shipments.add(
        Shipment(
            carrier=carrier,
            destination=Address(street="1 Main St", city=city),
        )
    )

# --8<-- [start:path]
# Shipments to one city
to_pune = shipments.query.filter(destination__city="Pune").all().items

# A lookup goes after the attribute, and a sort takes the same path
to_pu = (
    shipments.query.filter(destination__city__startswith="Pu")
    .order_by("-destination__city")
    .all()
    .items
)
# --8<-- [end:path]

context.pop()
