"""Add fields of the basic types to an aggregate, an entity and a value object.

Usage:
    python add_simple_field.py
"""

from datetime import UTC, date, datetime
from decimal import Decimal as D

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    Decimal,
    Float,
    HasMany,
    Identifier,
    Integer,
    String,
    Text,
    ValueObject,
)

domain = Domain()


def utc_now():
    return datetime.now(UTC)


@domain.aggregate
class Product:
    """A product for sale."""

    name: String(required=True, max_length=200, min_length=3)
    sku: String(required=True, max_length=50, unique=True)
    description: Text()

    price: Decimal(
        required=True, precision=19, scale=4, min_value=0.01, max_value=999999.99
    )
    stock_count: Integer(default=0, min_value=0, max_value=100000)
    weight_kg: Float(min_value=0.1, max_value=1000.0)

    is_active: Boolean(default=True)
    is_featured: Boolean(default=False)

    created_at: DateTime(default=utc_now)
    available_from: Date()

    category: String(
        required=True, choices=["electronics", "clothing", "food", "books", "toys"]
    )

    discount_percent: Float(default=0.0, min_value=0.0, max_value=100.0)


@domain.aggregate
class Order:
    """A customer order and its line items."""

    order_number: String(required=True, max_length=50, identifier=True)
    customer_id: Identifier(required=True)
    status: String(
        default="draft",
        choices=["draft", "placed", "shipped", "delivered", "cancelled"],
    )
    created_at: DateTime(default=utc_now)

    line_items = HasMany("LineItem")


@domain.entity(part_of="Order")
class LineItem:
    """One product on an order, with its quantity and price."""

    product_id: Identifier(required=True)
    # The order shows the name without loading the Product.
    product_name: String(required=True, max_length=200)

    quantity: Integer(required=True, min_value=1, max_value=1000)
    unit_price: Decimal(required=True, precision=19, scale=4, min_value=0.01)

    # Price calculations use the discount, so it is a Decimal.
    discount_percent: Decimal(
        precision=5, scale=2, default=0, min_value=0, max_value=100
    )

    notes: String(max_length=500)

    @property
    def subtotal(self) -> D:
        base = self.quantity * self.unit_price
        discount = base * (self.discount_percent / 100)
        return base - discount


@domain.value_object
class ContactInfo:
    """The email, phone and website where a customer can be reached."""

    email: String(required=True, max_length=254)
    phone: String(max_length=20)
    website: String(max_length=255)


@domain.aggregate
class Customer:
    """A customer and their contact details."""

    customer_id: String(required=True, max_length=50, identifier=True)
    name: String(required=True, max_length=100)

    contact: ValueObject(ContactInfo, required=True)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        product = Product(
            name="Wireless Mouse",
            sku="MOUSE-001",
            description="Ergonomic wireless mouse with USB receiver",
            price=D("29.99"),
            stock_count=50,
            weight_kg=0.15,
            category="electronics",
            is_active=True,
            is_featured=True,
            available_from=date.today(),
            discount_percent=10.0,
        )

        print("Product created:")
        print(f"  Name: {product.name}")
        print(f"  SKU: {product.sku}")
        print(f"  Price: ${product.price:.2f}")
        print(f"  Discount: {product.discount_percent}%")
        print(f"  Stock: {product.stock_count} units")
        print(f"  Weight: {product.weight_kg} kg")
        print(f"  Category: {product.category}")
        print(f"  Active: {product.is_active}")
        print(f"  Featured: {product.is_featured}")
        print()

        order = Order(
            order_number="ORD-2024-001", customer_id="CUST-123", status="draft"
        )

        line_item = LineItem(
            product_id="PROD-001",
            product_name="Wireless Mouse",
            quantity=2,
            unit_price=D("29.99"),
            discount_percent=D("10"),
            notes="Gift wrap requested",
        )
        order.add_line_items(line_item)

        print("Order created:")
        print(f"  Order Number: {order.order_number}")
        print(f"  Customer: {order.customer_id}")
        print(f"  Status: {order.status}")
        print(f"  Line items: {len(order.line_items)}")
        print()

        print("Line Item:")
        print(f"  Product: {line_item.product_name}")
        print(f"  Quantity: {line_item.quantity}")
        print(f"  Unit Price: ${line_item.unit_price:.2f}")
        print(f"  Discount: {line_item.discount_percent}%")
        print(f"  Subtotal: ${line_item.subtotal:.2f}")
        print(f"  Notes: {line_item.notes}")
        print()

        print("Testing field validation:")

        try:
            valid_product = Product(
                name="Test Product",
                sku="TEST-001",
                price=D("50.00"),
                category="electronics",
            )
            print("  ✓ Valid price accepted")
        except ValidationError as e:
            print(f"  ✗ Unexpected error: {e}")

        try:
            invalid_product = Product(
                name="Test Product",
                sku="TEST-002",
                price=D("0"),
                category="electronics",
            )
            print("  ✗ Invalid price was accepted (should have failed!)")
        except ValidationError:
            print("  ✓ Invalid price rejected: Price below minimum")

        try:
            incomplete_product = Product(name="Test Product")
            print("  ✗ Missing required fields accepted (should have failed!)")
        except ValidationError:
            print("  ✓ Missing required fields rejected")
