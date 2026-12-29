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

from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer order."""

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")


class Product(Aggregate):
    """A product for sale."""

    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=200)


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime


class ProductCreated(Event, part_of="Product"):
    """A product was created."""

    __version__ = 1

    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=200)
    created_at: datetime


class OrderCancelled(Event, part_of="Order"):
    """An order was cancelled."""

    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    cancelled_at: datetime
    reason: str = field(max_length=500)


domain.init()


if __name__ == "__main__":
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
