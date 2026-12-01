"""Hold one ShippingInfo entity in an Order through a HasOne association.

Usage:
    order = Order(customer_id="C123")
    shipping = ShippingInfo(address="123 Main St", city="NYC", postal_code="10001")
    order.shipping_info = shipping
    domain.repository_for(Order).add(order)
"""

from decimal import Decimal as D  # Aliased so it does not clash with the Decimal field.

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import Decimal, HasMany, HasOne, Identifier, Integer, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer order. It ships only with line items and a complete address."""

    customer_id: Identifier(required=True)
    status: String(max_length=20, default="pending")

    line_items = HasMany("LineItem")

    shipping_info = HasOne("ShippingInfo")

    @property
    def total_amount(self) -> D:
        return sum((item.subtotal for item in self.line_items), D("0"))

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


@domain.entity(part_of="Order")
class LineItem:
    """One product line of an order."""

    product_id: Identifier(required=True)
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True, min_value=0)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price


@domain.entity(part_of="Order")
class ShippingInfo:
    """The delivery address of an order. An order ships only to a complete address."""

    address: String(required=True, max_length=500)
    city: String(required=True, max_length=100)
    state: String(max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(max_length=50, default="USA")
    phone: String(max_length=20)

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


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order(customer_id="CUST-12345")

        item1 = LineItem(
            product_id="PROD-001",
            product_name="Laptop",
            quantity=1,
            unit_price=D("999.99"),
        )
        item2 = LineItem(
            product_id="PROD-002",
            product_name="Mouse",
            quantity=2,
            unit_price=D("29.99"),
        )
        order.add_line_items([item1, item2])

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
