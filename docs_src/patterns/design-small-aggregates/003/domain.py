from protean import Aggregate, Domain
from protean.fields import auto

domain = Domain(name="SmallAggregatesIdentifierField")


# --8<-- [start:identifiers]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str  # References Customer aggregate
    product_id: str  # References Product aggregate


class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: OrderId  # References Order aggregate
    carrier_id: str  # References Carrier aggregate


# --8<-- [end:identifiers]

domain.init()
