from protean import Aggregate, Domain, Projection
from protean.fields import Auto, Boolean, Identifier, String

domain = Domain(name="Shipping")


# --8<-- [start:shipment]
class Shipment(Aggregate):
    shipment_id: Auto(identifier=True)
    order_id: Identifier(required=True)  # Correlates to Order context
    customer_id: Identifier(required=True)  # Correlates to Sales context
    warehouse_id: Identifier(required=True)  # Correlates to Inventory context


# --8<-- [end:shipment]


# --8<-- [start:customer-reference]
class CustomerReference(Projection):
    """Read-only reference to a customer, built from Sales events."""

    customer_id: Identifier(identifier=True)
    name: String()
    email: String()
    is_active: Boolean(default=True)


# --8<-- [end:customer-reference]

domain.init()
