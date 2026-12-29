"""Define commands with simple fields for three aggregates.

Usage:
    from protean import Domain
    domain = Domain()

    command = PlaceOrder(
        order_id="ORD-001",
        customer_id="CUST-123",
        product_id="PROD-001",
        quantity=2,
        total_amount=Decimal("59.98"),
    )
"""

from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Command, Domain
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_id: str
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")


class User(Aggregate):
    """A registered user."""

    user_id: str
    email: str = field(max_length=254)


class Reservation(Aggregate):
    """A booking a customer makes."""

    reservation_id: str
    status: str = field(max_length=20, default="pending")


class PlaceOrder(Command, part_of="Order"):
    """A request to place a new order."""

    order_id: str
    customer_id: str = field(max_length=36)
    product_id: str = field(max_length=36)
    quantity: int
    total_amount: Decimal = field(precision=19, scale=4)


class RegisterUser(Command, part_of="User"):
    """A request to register a new user."""

    user_id: str
    email: str = field(max_length=254)
    username: str = field(max_length=50)
    registered_at: datetime | None = None


class CancelReservation(Command, part_of="Reservation"):
    """A request to cancel an existing reservation."""

    reservation_id: str
    cancelled_at: datetime
    reason: str = field(max_length=500)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        place_order = PlaceOrder(
            order_id="ORD-12345",
            customer_id="CUST-67890",
            product_id="PROD-001",
            quantity=2,
            total_amount=99.98,
        )

        print(f"Command: {place_order.__class__.__name__}")
        print(f"Order ID: {place_order.order_id}")
        print(f"Customer ID: {place_order.customer_id}")
        print(f"Product ID: {place_order.product_id}")
        print(f"Quantity: {place_order.quantity}")
        print(f"Total Amount: {place_order.total_amount}")
        print(f"Payload: {place_order.payload}")

        try:
            place_order.order_id = "CHANGED"
        except Exception as e:
            print(f"\nCommands are immutable: {type(e).__name__}")

        register_user = RegisterUser(
            user_id="USER-001",
            email="alice@example.com",
            username="alice_smith",
            registered_at=datetime.now(UTC),
        )

        print(f"\nCommand: {register_user.__class__.__name__}")
        print(f"User ID: {register_user.user_id}")
        print(f"Email: {register_user.email}")

        cancel = CancelReservation(
            reservation_id="RES-999",
            cancelled_at=datetime.now(UTC),
            reason="Customer requested cancellation",
        )

        print(f"\nCommand: {cancel.__class__.__name__}")
        print(f"Reservation ID: {cancel.reservation_id}")
        print(f"Reason: {cancel.reason}")
