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

from protean import Domain
from protean.fields import DateTime, Decimal, String, ValueObject

domain = Domain()


@domain.value_object
class Money:
    """An amount of money in one currency."""

    amount: Decimal(precision=19, scale=4, required=True)
    currency: String(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)


@domain.value_object
class Address:
    """A postal address."""

    street: String(required=True, max_length=200)
    city: String(required=True, max_length=100)
    state: String(max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)


@domain.aggregate
class Order:
    """A customer order."""

    order_id: String(required=True, identifier=True)


@domain.aggregate
class Payment:
    """A payment for an order."""

    payment_id: String(required=True, identifier=True)


@domain.event(part_of="Order")
class OrderPlaced:
    """An order was placed."""

    __version__ = 1

    order_id: String(required=True, identifier=True)
    customer_id: String(required=True)

    total = ValueObject(Money, required=True)
    shipping_address = ValueObject(Address, required=True)
    billing_address = ValueObject(Address)

    placed_at: DateTime(required=True)


@domain.event(part_of="Payment")
class PaymentProcessed:
    """A payment was processed."""

    __version__ = 1

    payment_id: String(required=True, identifier=True)
    order_id: String(required=True)

    amount = ValueObject(Money, required=True)

    processed_at: DateTime(required=True)
    payment_method: String(required=True, max_length=50)


@domain.event(part_of="Order")
class OrderShipped:
    """An order was shipped."""

    __version__ = 1

    order_id: String(required=True, identifier=True)
    shipped_at: DateTime(required=True)

    shipping_address = ValueObject(Address, required=True)

    tracking_number: String(required=True, max_length=100)
    carrier: String(required=True, max_length=50)


if __name__ == "__main__":
    domain.init(traverse=False)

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
