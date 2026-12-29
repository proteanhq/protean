"""Embed Money and Address value objects in an Order aggregate and its lines.

Usage:
    python value_object_in_aggregate/domain.py
"""

from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain()


class Money(ValueObject):
    """An amount of money in one currency."""

    currency: str = field(max_length=3, default="USD")
    amount: Decimal = field(precision=19, scale=4, default=Decimal(0))

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(currency=self.currency, amount=self.amount + other.amount)

    def multiply(self, factor: int) -> "Money":
        return Money(currency=self.currency, amount=self.amount * factor)


class Address(ValueObject):
    """A postal address that orders ship to."""

    street: str = field(max_length=100)
    city: str = field(max_length=50)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)

    @property
    def full_address(self) -> str:
        return f"{self.street}, {self.city}, {self.state} {self.postal_code}, {self.country}"


class OrderLine(Entity, part_of="Order"):
    """One product line on an order."""

    product_id: str = field(max_length=50)
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1)
    unit_price: Money

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Order(Aggregate):
    """A customer's request to buy products."""

    order_number: str = field(identifier=True, max_length=20)
    customer_id: str

    shipping_address: Address
    total_amount: Money

    line_items: list[OrderLine] = field(default_factory=list)

    status: str = field(
        max_length=20,
        choices=["pending", "confirmed", "shipped", "delivered"],
        default="pending",
    )
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def calculate_total(self) -> Money:
        if not self.line_items:
            return Money(currency="USD", amount=Decimal("0"))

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
            total_amount=Money(currency="USD", amount=Decimal("0")),
        )

        print(f"Order: {order.order_number}")
        print(f"Customer: {order.customer_id}")
        print(f"Shipping to: {order.shipping_address.full_address}")
        print(f"Status: {order.status}")

        order.line_items.append(
            OrderLine(
                product_id="PROD-001",
                product_name="Laptop",
                quantity=1,
                unit_price=Money(currency="USD", amount=Decimal("1200.00")),
            )
        )
        order.line_items.append(
            OrderLine(
                product_id="PROD-002",
                product_name="Mouse",
                quantity=2,
                unit_price=Money(currency="USD", amount=Decimal("25.00")),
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
