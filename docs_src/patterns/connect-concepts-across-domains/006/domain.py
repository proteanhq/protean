from protean import Aggregate, Domain, Projection
from protean.fields import auto

domain = Domain(name="Shipping")


# --8<-- [start:shipment]
class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: str  # Correlates to Order context
    customer_id: str  # Correlates to Sales context
    warehouse_id: str  # Correlates to Inventory context


# --8<-- [end:shipment]


# --8<-- [start:customer-reference]
class CustomerReference(Projection):
    """Read-only reference to a customer, built from Sales events."""

    customer_id: str = auto(identifier=True)
    name: str | None = None
    email: str | None = None
    is_active: bool = True


# --8<-- [end:customer-reference]

domain.init()
