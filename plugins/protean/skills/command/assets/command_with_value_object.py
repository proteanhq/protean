"""Carry money amounts and addresses in commands as value objects.

Usage:
    from protean import Domain
    domain = Domain()

    command = UpdateCustomerAddress(
        customer_id="CUST-001",
        new_address=Address(street="123 Main St", city="SF", ...),
    )
"""

from protean import Domain
from protean.fields import Decimal, Identifier, String, ValueObject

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
    """A customer's order."""

    order_id: Identifier(required=True)


@domain.aggregate
class Customer:
    """A customer."""

    customer_id: Identifier(required=True)


@domain.aggregate
class Payment:
    """A payment for an order."""

    payment_id: Identifier(required=True)


@domain.command(part_of="Order")
class PlaceOrder:
    """A request to place an order with its total and addresses."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    total = ValueObject(Money, required=True)
    shipping_address = ValueObject(Address, required=True)
    billing_address = ValueObject(Address)


@domain.command(part_of="Customer")
class UpdateCustomerAddress:
    """A request to change a customer's address."""

    customer_id: Identifier(required=True)
    new_address = ValueObject(Address, required=True)


@domain.command(part_of="Payment")
class InitiatePayment:
    """A request to start a payment for an order."""

    payment_id: Identifier(required=True)
    order_id: String(required=True)
    amount = ValueObject(Money, required=True)
    payment_method: String(required=True, max_length=50)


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

        place_order = PlaceOrder(
            order_id="ORD-98765",
            customer_id="CUST-12345",
            total=total,
            shipping_address=shipping_addr,
            billing_address=billing_addr,
        )

        print(f"Command: {place_order.__class__.__name__}")
        print(f"Order ID: {place_order.order_id}")
        print(f"Total: {place_order.total.amount} {place_order.total.currency}")
        print(
            f"Shipping: {place_order.shipping_address.street}, "
            f"{place_order.shipping_address.city}, "
            f"{place_order.shipping_address.state}"
        )

        update_address = UpdateCustomerAddress(
            customer_id="CUST-12345",
            new_address=Address(
                street="100 New Street",
                city="Oakland",
                state="CA",
                postal_code="94601",
                country="USA",
            ),
        )

        print(f"\nCommand: {update_address.__class__.__name__}")
        print(f"New City: {update_address.new_address.city}")

        payment = InitiatePayment(
            payment_id="PAY-001",
            order_id="ORD-98765",
            amount=Money(amount=149.99, currency="USD"),
            payment_method="credit_card",
        )

        print(f"\nCommand: {payment.__class__.__name__}")
        print(f"Payment Amount: {payment.amount.amount} {payment.amount.currency}")
        print(f"Payment Method: {payment.payment_method}")

        try:
            total.amount = 999.99
        except Exception as e:
            print(f"\nValue objects are immutable: {type(e).__name__}")
