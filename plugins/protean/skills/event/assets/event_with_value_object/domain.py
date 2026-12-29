"""Carry Money and Address value objects in Order and Payment events.

Usage:
    from protean import Domain
    domain = Domain()

    event = OrderPlaced(
        order_id="ORD-001",
        customer_id="CUST-123",
        total=Money(amount=99.99, currency="USD"),
        shipping_address=Address(street="123 Main St", city="SF", ...),
        placed_at=datetime.now(timezone.utc)
    )
"""

from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Domain, Event, ValueObject
from protean.fields import field

domain = Domain()


class Money(ValueObject):
    """An amount of money in one currency."""

    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)


class Address(ValueObject):
    """A postal address."""

    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)


class Order(Aggregate):
    """A customer order."""

    order_id: str = field(identifier=True, max_length=36)


class Payment(Aggregate):
    """A payment for an order."""

    payment_id: str = field(identifier=True, max_length=36)


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)

    total: Money
    shipping_address: Address
    billing_address: Address | None = None

    placed_at: datetime


class PaymentProcessed(Event, part_of="Payment"):
    """A payment was processed."""

    __version__ = 1

    payment_id: str = field(identifier=True, max_length=36)
    order_id: str = field(max_length=36)

    amount: Money

    processed_at: datetime
    payment_method: str = field(max_length=50)


class OrderShipped(Event, part_of="Order"):
    """An order was shipped."""

    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    shipped_at: datetime

    shipping_address: Address

    tracking_number: str = field(max_length=100)
    carrier: str = field(max_length=50)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        total = Money(amount=149.99, currency="USD")

        shipping_addr = Address(
            street="456 Market Street",
            city="San Francisco",
            state="CA",
            postal_code="94102",
            country="USA",
        )

        billing_addr = Address(
            street="789 Mission Street",
            city="San Francisco",
            state="CA",
            postal_code="94103",
            country="USA",
        )

        order_placed = OrderPlaced(
            order_id="ORD-98765",
            customer_id="CUST-12345",
            total=total,
            shipping_address=shipping_addr,
            billing_address=billing_addr,
            placed_at=datetime.now(UTC),
        )

        print(f"Event: {order_placed.__class__.__name__}")
        print(f"Order ID: {order_placed.order_id}")
        print(f"Total: {order_placed.total.amount} {order_placed.total.currency}")
        print(
            f"Shipping: {order_placed.shipping_address.street}, "
            f"{order_placed.shipping_address.city}, "
            f"{order_placed.shipping_address.state}"
        )

        payment = PaymentProcessed(
            payment_id="PAY-001",
            order_id="ORD-98765",
            amount=Money(amount=149.99, currency="USD"),
            processed_at=datetime.now(UTC),
            payment_method="credit_card",
        )

        print(f"\nEvent: {payment.__class__.__name__}")
        print(f"Payment Amount: {payment.amount.amount} {payment.amount.currency}")
        print(f"Payment Method: {payment.payment_method}")

        try:
            total.amount = 999.99
        except Exception as e:
            print(f"\nValue objects are immutable: {type(e).__name__}")
