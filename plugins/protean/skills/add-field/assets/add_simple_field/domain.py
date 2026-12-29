"""Add fields of the basic types to an aggregate, an entity and a value object.

Usage:
    python add_simple_field/domain.py
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from protean import Aggregate, Domain, Entity, ValueObject
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class Product(Aggregate):
    """A product for sale."""

    name: str = field(max_length=200, min_length=3)
    sku: str = field(max_length=50, unique=True)
    description: str | None = None

    price: Decimal = field(
        precision=19, scale=4, min_value=Decimal("0.01"), max_value=Decimal("999999.99")
    )
    stock_count: int = field(min_value=0, max_value=100000, default=0)
    weight_kg: float | None = field(min_value=0.1, max_value=1000.0, default=None)

    is_active: bool = True
    is_featured: bool = False

    created_at: datetime = field(default_factory=utc_now)
    available_from: date | None = None

    category: str = field(
        max_length=50, choices=["electronics", "clothing", "food", "books", "toys"]
    )

    discount_percent: float = field(min_value=0.0, max_value=100.0, default=0.0)


class Order(Aggregate):
    """A customer's order."""

    order_number: str = field(identifier=True, max_length=50)
    customer_id: str
    status: str = field(
        max_length=20,
        choices=["draft", "placed", "shipped", "delivered", "cancelled"],
        default="draft",
    )
    created_at: datetime = field(default_factory=utc_now)

    line_items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of="Order"):
    """One product on an order."""

    product_id: str
    # The order shows the name without loading the Product.
    product_name: str = field(max_length=200)

    quantity: int = field(min_value=1, max_value=1000)
    unit_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))

    # Price calculations use the discount, so it is a Decimal.
    discount_percent: Decimal = field(
        precision=5, scale=2, min_value=0, max_value=100, default=Decimal(0)
    )

    notes: str | None = field(max_length=500, default=None)

    @property
    def subtotal(self) -> Decimal:
        base = self.quantity * self.unit_price
        discount = base * (self.discount_percent / 100)
        return base - discount


class ContactInfo(ValueObject):
    """The ways to reach a customer."""

    email: str = field(max_length=254)
    phone: str | None = field(max_length=20, default=None)
    website: str | None = field(max_length=255, default=None)


class Customer(Aggregate):
    """A person or business that buys from the store."""

    customer_id: str = field(identifier=True, max_length=50)
    name: str = field(max_length=100)

    contact: ContactInfo


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        product = Product(
            name="Wireless Mouse",
            sku="MOUSE-001",
            description="Ergonomic wireless mouse with USB receiver",
            price=Decimal("29.99"),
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
            unit_price=Decimal("29.99"),
            discount_percent=Decimal("10"),
            notes="Gift wrap requested",
        )
        order.line_items.append(line_item)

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
                price=Decimal("50.00"),
                category="electronics",
            )
            print("  ✓ Valid price accepted")
        except ValidationError as e:
            print(f"  ✗ Unexpected error: {e}")

        try:
            invalid_product = Product(
                name="Test Product",
                sku="TEST-002",
                price=Decimal("0"),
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
