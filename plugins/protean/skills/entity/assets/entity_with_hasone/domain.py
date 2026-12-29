"""Hold one optional ShippingInfo entity in an Order.

Usage:
    order = Order(customer_id="C123")
    shipping = ShippingInfo(address="123 Main St", city="NYC", postal_code="10001")
    order.shipping_info = shipping
    domain.repository_for(Order).add(order)
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer order. It ships only with line items and a complete address."""

    customer_id: str
    status: str = field(max_length=20, default="pending")

    line_items: list["LineItem"] = field(default_factory=list)

    shipping_info: "ShippingInfo | None" = None

    @property
    def total_amount(self) -> Decimal:
        return sum((item.subtotal for item in self.line_items), Decimal("0"))

    @property
    def is_shippable(self) -> bool:
        return self.shipping_info is not None and len(self.line_items) > 0

    def validate_for_shipment(self):
        if not self.line_items:
            raise ValidationError(
                {"line_items": ["Order must have at least one line item"]}
            )
        if self.shipping_info is None:
            raise ValidationError(
                {"shipping_info": ["Order must have shipping information"]}
            )
        if not self.shipping_info.is_valid:
            raise ValidationError({"shipping_info": ["Shipping address is incomplete"]})

    def ship(self):
        self.validate_for_shipment()
        self.status = "shipped"


class LineItem(Entity, part_of="Order"):
    """One product line of an order."""

    product_id: str
    product_name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price


class ShippingInfo(Entity, part_of="Order"):
    """The delivery address of an order. An order ships only to a complete address."""

    address: str = field(max_length=500)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50, default="USA")
    phone: str | None = field(max_length=20, default=None)

    @property
    def is_valid(self) -> bool:
        return all(
            [
                self.address,
                self.city,
                self.postal_code,
                self.country,
            ]
        )

    @property
    def full_address(self) -> str:
        parts = [self.address, self.city]
        if self.state:
            parts.append(self.state)
        parts.extend([self.postal_code, self.country])
        return ", ".join(parts)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(customer_id="CUST-12345")

        item1 = LineItem(
            product_id="PROD-001",
            product_name="Laptop",
            quantity=1,
            unit_price=Decimal("999.99"),
        )
        item2 = LineItem(
            product_id="PROD-002",
            product_name="Mouse",
            quantity=2,
            unit_price=Decimal("29.99"),
        )
        order.line_items.extend([item1, item2])

        shipping = ShippingInfo(
            address="123 Main Street",
            city="San Francisco",
            state="CA",
            postal_code="94102",
            country="USA",
            phone="+1-555-0123",
        )
        order.shipping_info = shipping

        print(f"Order ID: {order.id}")
        print(f"Customer: {order.customer_id}")
        print(f"Line items: {len(order.line_items)}")
        print(f"Total: ${order.total_amount:.2f}")

        print("\nShipping to:")
        print(f"  {order.shipping_info.full_address}")
        print(f"  Phone: {order.shipping_info.phone}")
        print(f"  Valid: {order.shipping_info.is_valid}")

        print(f"\nIs shippable: {order.is_shippable}")

        order.ship()
        print(f"Order status: {order.status}")

        print(f"\nShipping info's order ID: {shipping.order_id}")
