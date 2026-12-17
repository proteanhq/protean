"""Embed Money and Address value objects in an Order aggregate and its lines.

Usage:
    python value_object_in_aggregate/domain.py
"""

from datetime import UTC, datetime
from decimal import Decimal as D

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import DateTime, Decimal, HasMany, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Money(ValueObject):
    """An amount of money in one currency."""

    currency: String(max_length=3, default="USD")
    amount: Decimal(precision=19, scale=4, default=0)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(currency=self.currency, amount=self.amount + other.amount)

    def multiply(self, factor: int) -> "Money":
        return Money(currency=self.currency, amount=self.amount * factor)


class Address(ValueObject):
    """A postal address that orders ship to."""

    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)

    @property
    def full_address(self) -> str:
        return f"{self.street}, {self.city}, {self.state} {self.postal_code}, {self.country}"


class OrderLine(Entity, part_of="Order"):
    """One product line on an order."""

    product_id: String(required=True, max_length=50)
    product_name: String(required=True, max_length=100)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Order(Aggregate):
    """A customer's request to buy products."""

    order_number: String(required=True, max_length=20, identifier=True)
    customer_id: Identifier(required=True)

    shipping_address = ValueObjectField(Address, required=True)
    total_amount = ValueObjectField(Money, required=True)

    line_items = HasMany(OrderLine)

    status: String(
        max_length=20,
        choices=["pending", "confirmed", "shipped", "delivered"],
        default="pending",
    )
    created_at: DateTime(default=lambda: datetime.now(UTC))

    def calculate_total(self) -> Money:
        if not self.line_items:
            return Money(currency="USD", amount=D("0"))

        total = self.line_items[0].line_total
        for item in self.line_items[1:]:
            total = total.add(item.line_total)

        return total

    def update_total(self):
        self.total_amount = self.calculate_total()

    def confirm(self):
        if not self.line_items:
            raise ValueError("Order cannot be confirmed without line items")

        self.update_total()

        self.status = "confirmed"

    def confirm_order(self):
        if self.status != "pending":
            raise ValueError(f"Cannot confirm order in status: {self.status}")

        self.total_amount = self.calculate_total()

        self.status = "confirmed"

    def ship_order(self):
        if self.status != "confirmed":
            raise ValueError(f"Cannot ship order in status: {self.status}")

        self.status = "shipped"

    def update_shipping_address(self, new_address: Address):
        if self.status in ["shipped", "delivered"]:
            raise ValueError("Cannot update address for shipped/delivered orders")

        self.shipping_address = new_address


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(
            order_number="ORD-2024-001",
            customer_id="CUST-123",
            shipping_address=Address(
                street="123 Main Street",
                city="Springfield",
                state="IL",
                postal_code="62701",
                country="USA",
            ),
            # Placeholder until confirm() computes the total.
            total_amount=Money(currency="USD", amount=D("0")),
        )

        print(f"Order: {order.order_number}")
        print(f"Customer: {order.customer_id}")
        print(f"Shipping to: {order.shipping_address.full_address}")
        print(f"Status: {order.status}")

        order.add_line_items(
            OrderLine(
                product_id="PROD-001",
                product_name="Laptop",
                quantity=1,
                unit_price=Money(currency="USD", amount=D("1200.00")),
            )
        )
        order.add_line_items(
            OrderLine(
                product_id="PROD-002",
                product_name="Mouse",
                quantity=2,
                unit_price=Money(currency="USD", amount=D("25.00")),
            )
        )

        print("\n--- Line Items ---")
        for item in order.line_items:
            print(
                f"  {item.product_name}: {item.quantity} x {item.unit_price.amount} = {item.line_total.amount}"
            )

        order.confirm_order()
        print("\nOrder confirmed!")
        print(f"Total: {order.total_amount.currency} {order.total_amount.amount}")
        print(f"Status: {order.status}")

        new_address = Address(
            street="456 Oak Avenue",
            city="Springfield",
            state="IL",
            postal_code="62702",
            country="USA",
        )
        order.update_shipping_address(new_address)
        print(f"\nAddress updated to: {order.shipping_address.full_address}")

        order.ship_order()
        print(f"Order shipped! Status: {order.status}")

        print("\n--- Testing business rules ---")
        try:
            order.update_shipping_address(
                Address(
                    street="999 New Street",
                    city="Other City",
                    state="CA",
                    postal_code="90001",
                    country="USA",
                )
            )
            print("Should have failed!")
        except ValueError as e:
            print(f"Business rule enforced: {e}")

        print("\n--- Alternative initialization ---")
        order2 = Order(
            order_number="ORD-2024-002",
            customer_id="CUST-456",
            shipping_address_street="789 Elm Street",
            shipping_address_city="Boston",
            shipping_address_state="MA",
            shipping_address_postal_code="02101",
            shipping_address_country="USA",
            total_amount_currency="USD",
            total_amount_amount=D("500.00"),
        )
        print(f"Order 2: {order2.order_number}")
        print(f"Shipping to: {order2.shipping_address.full_address}")
        print(f"Total: {order2.total_amount.currency} {order2.total_amount.amount}")
