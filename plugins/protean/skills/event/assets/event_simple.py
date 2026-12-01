"""Define delta events for an Order and a Product.

Usage:
    from protean import Domain
    domain = Domain()

    event = OrderPlaced(
        order_id="ORD-001",
        customer_id="CUST-123",
        placed_at=datetime.now(timezone.utc)
    )
"""

from datetime import UTC, datetime

from protean import Domain
from protean.fields import DateTime, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer order."""

    order_id: String(required=True, identifier=True)
    customer_id: String(required=True)
    status: String(default="draft")


@domain.aggregate
class Product:
    """A product for sale."""

    product_id: String(required=True, identifier=True)
    name: String(required=True, max_length=200)


@domain.event(part_of="Order")
class OrderPlaced:
    """An order was placed."""

    __version__ = 1

    order_id: String(required=True, identifier=True)
    customer_id: String(required=True)
    placed_at: DateTime(required=True)


@domain.event(part_of="Product")
class ProductCreated:
    """A product was created."""

    __version__ = 1

    product_id: String(required=True, identifier=True)
    name: String(required=True, max_length=200)
    created_at: DateTime(required=True)


@domain.event(part_of="Order")
class OrderCancelled:
    """An order was cancelled."""

    __version__ = 1

    order_id: String(required=True, identifier=True)
    cancelled_at: DateTime(required=True)
    reason: String(required=True, max_length=500)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order_placed = OrderPlaced(
            order_id="ORD-12345",
            customer_id="CUST-67890",
            placed_at=datetime.now(UTC),
        )

        print(f"Event: {order_placed.__class__.__name__}")
        print(f"Order ID: {order_placed.order_id}")
        print(f"Customer ID: {order_placed.customer_id}")
        print(f"Placed At: {order_placed.placed_at}")
        print(f"Version: {order_placed.__version__}")

        try:
            order_placed.order_id = "CHANGED"
        except Exception as e:
            print(f"\nEvents are immutable: {type(e).__name__}")

        product_created = ProductCreated(
            product_id="PROD-001",
            name="Wireless Mouse",
            created_at=datetime.now(UTC),
        )

        print(f"\nEvent: {product_created.__class__.__name__}")
        print(f"Product ID: {product_created.product_id}")
        print(f"Name: {product_created.name}")
