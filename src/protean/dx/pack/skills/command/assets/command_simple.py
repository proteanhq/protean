"""Define commands with simple fields for three aggregates.

Usage:
    from protean import Domain
    domain = Domain()

    command = PlaceOrder(
        order_id="ORD-001",
        customer_id="CUST-123",
        product_id="PROD-001",
        quantity=2
    )
"""

from datetime import UTC, datetime

from protean import Domain
from protean.fields import DateTime, Decimal, Float, Identifier, Integer, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer's order."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    status: String(default="draft")


@domain.aggregate
class User:
    """A registered user."""

    user_id: Identifier(required=True)
    email: String(required=True)


@domain.aggregate
class Reservation:
    """A booking that can be cancelled."""

    reservation_id: Identifier(required=True)
    status: String(default="pending")


@domain.command(part_of="Order")
class PlaceOrder:
    """A request to place a new order."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    product_id: String(required=True)
    quantity: Integer(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="User")
class RegisterUser:
    """A request to register a new user."""

    user_id: Identifier(required=True)
    email: String(required=True, max_length=250)
    username: String(required=True, max_length=50)
    registered_at: DateTime()


@domain.command(part_of="Reservation")
class CancelReservation:
    """A request to cancel an existing reservation."""

    reservation_id: Identifier(required=True)
    cancelled_at: DateTime(required=True)
    reason: String(required=True, max_length=500)


if __name__ == "__main__":
    domain.init(traverse=False)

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
