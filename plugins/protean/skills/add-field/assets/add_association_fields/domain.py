"""Add child entity, list and identifier fields to aggregates.

Usage:
    python add_association_fields/domain.py
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_number: str = field(identifier=True, max_length=50)
    customer_id: str
    status: str = field(
        max_length=20,
        choices=["draft", "placed", "shipped", "delivered"],
        default="draft",
    )

    shipping_info: "ShippingInfo | None" = None


class ShippingInfo(Entity, part_of="Order"):
    """The address an order ships to."""

    address: str = field(max_length=500)
    city: str = field(max_length=100)
    state: str = field(max_length=50)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50, default="USA")

    @property
    def full_address(self) -> str:
        return f"{self.address}, {self.city}, {self.state} {self.postal_code}, {self.country}"


class ShoppingCart(Aggregate):
    """The products a customer has chosen to buy."""

    cart_id: str = field(identifier=True, max_length=50)
    customer_id: str

    items: list["CartItem"] = field(default_factory=list)

    @property
    def total_items(self) -> int:
        return sum(item.quantity for item in self.items)

    @property
    def subtotal(self) -> Decimal:
        return sum((item.line_total for item in self.items), Decimal("0"))


class CartItem(Entity, part_of="ShoppingCart"):
    """One product in a shopping cart."""

    product_id: str = field(max_length=50)
    product_name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))

    @property
    def line_total(self) -> Decimal:
        return self.quantity * self.unit_price


class BlogPost(Aggregate):
    """An article published on a blog."""

    title: str = field(max_length=200)
    content: str = field(max_length=10000)
    author_id: str

    comments: list["Comment"] = field(default_factory=list)
    attachments: list["Attachment"] = field(default_factory=list)

    tags: list[str] = field(default_factory=list)

    @property
    def comment_count(self) -> int:
        return len(self.comments)

    @property
    def attachment_names(self) -> list:
        return [attachment.file_name for attachment in self.attachments]


class Comment(Entity, part_of="BlogPost"):
    """A reader's comment on a blog post."""

    author_name: str = field(max_length=100)
    content: str = field(max_length=1000)
    # A string keeps the example short. A real app uses `datetime`.
    created_at: str = field(max_length=32)


class Attachment(Entity, part_of="BlogPost"):
    """A file attached to a blog post."""

    file_name: str = field(max_length=255)
    size_bytes: int = field(min_value=0)


class Invoice(Aggregate):
    """A bill sent to a customer."""

    invoice_number: str = field(identifier=True, max_length=50)
    customer_id: str
    status: str = field(
        max_length=20, choices=["draft", "sent", "paid", "overdue"], default="draft"
    )

    line_items: list["InvoiceLineItem"] = field(default_factory=list)

    def add_product_line(self, description: str, quantity: int, unit_price: Decimal):
        if quantity > 1000:
            raise ValueError("Quantity exceeds maximum per line")

        line = InvoiceLineItem(
            description=description, quantity=quantity, unit_price=unit_price
        )

        self.line_items.append(line)

    def remove_product_line(self, line_id: str):
        line = next((c for c in self.line_items if c.id == line_id), None)
        if line is None:
            raise ValidationError({"line_items": [f"No line item with id {line_id}"]})

        self.line_items.remove(line)

    @property
    def total(self) -> Decimal:
        return sum((item.line_total for item in self.line_items), Decimal("0"))


class InvoiceLineItem(Entity, part_of="Invoice"):
    """One billed product or service on an invoice."""

    description: str = field(max_length=500)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))

    @property
    def line_total(self) -> Decimal:
        return self.quantity * self.unit_price


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print("=" * 60)
        print("Association Fields Demo")
        print("=" * 60)
        print()

        print("1. One Child Entity (Order -> ShippingInfo)")
        print("-" * 60)

        order = Order(order_number="ORD-001", customer_id="CUST-123", status="draft")

        order.shipping_info = ShippingInfo(
            address="123 Main Street",
            city="New York",
            state="NY",
            postal_code="10001",
            country="USA",
        )

        print(f"Order: {order.order_number}")
        print(f"Shipping Address: {order.shipping_info.full_address}")
        print()

        print("2. List of Child Entities (Cart -> Items)")
        print("-" * 60)

        cart = ShoppingCart(cart_id="CART-001", customer_id="CUST-123")

        items = [
            CartItem(
                product_id="PROD-001",
                product_name="Wireless Mouse",
                quantity=1,
                unit_price=Decimal("29.99"),
            ),
            CartItem(
                product_id="PROD-002",
                product_name="Keyboard",
                quantity=1,
                unit_price=Decimal("79.99"),
            ),
            CartItem(
                product_id="PROD-003",
                product_name="USB Cable",
                quantity=3,
                unit_price=Decimal("9.99"),
            ),
        ]

        cart.items.extend(items)

        print(f"Cart: {cart.cart_id}")
        print(f"Items in cart: {len(cart.items)}")
        print(f"Total items: {cart.total_items}")
        print(f"Subtotal: ${cart.subtotal:.2f}")
        print()

        print("Cart contents:")
        for item in cart.items:
            print(
                f"  - {item.product_name}: {item.quantity} x ${item.unit_price:.2f} = ${item.line_total:.2f}"
            )
        print()

        item_to_remove = cart.items[0]
        cart.items.remove(item_to_remove)

        print(f"After removing {item_to_remove.product_name}:")
        print(f"Items in cart: {len(cart.items)}")
        print(f"Subtotal: ${cart.subtotal:.2f}")
        print()

        print("3. Several Lists of Child Entities (BlogPost)")
        print("-" * 60)

        post = BlogPost(
            title="Getting Started with Protean",
            content="Protean is...",
            author_id="USER-001",
        )

        comments = [
            Comment(
                author_name="Alice", content="Great post!", created_at="2024-01-15"
            ),
            Comment(
                author_name="Bob", content="Very helpful.", created_at="2024-01-16"
            ),
        ]
        post.comments.extend(comments)

        post.attachments.extend(
            [
                Attachment(file_name="diagram.png", size_bytes=48213),
                Attachment(file_name="example.py", size_bytes=1820),
            ]
        )

        post.tags = ["python", "ddd", "protean"]

        print(f"Post: {post.title}")
        print(f"Comments: {post.comment_count}")
        for comment in post.comments:
            print(f"  - {comment.author_name}: {comment.content}")
        print()
        print(f"Attachments: {', '.join(post.attachment_names)}")
        print(f"Tags: {', '.join(post.tags)}")
        print()

        print("4. Methods that Change a Child List (Invoice)")
        print("-" * 60)

        invoice = Invoice(
            invoice_number="INV-2024-001", customer_id="CUST-123", status="draft"
        )

        invoice.add_product_line(
            "Consulting Services", quantity=10, unit_price=Decimal("150.00")
        )
        invoice.add_product_line(
            "Software License", quantity=1, unit_price=Decimal("499.99")
        )
        invoice.add_product_line(
            "Support (monthly)", quantity=12, unit_price=Decimal("99.99")
        )

        print(f"Invoice: {invoice.invoice_number}")
        print(f"Line items: {len(invoice.line_items)}")
        print()

        print("Invoice details:")
        for item in invoice.line_items:
            print(
                f"  {item.description}: {item.quantity} x ${item.unit_price:.2f} = ${item.line_total:.2f}"
            )
        print(f"\nTotal: ${invoice.total:.2f}")
        print()

        first_line_id = invoice.line_items[0].id
        invoice.remove_product_line(first_line_id)

        print("After removing first line:")
        print(f"Line items: {len(invoice.line_items)}")
        print(f"Total: ${invoice.total:.2f}")
        print()

        print("5. Finding Children with Comprehensions")
        print("-" * 60)

        cart2 = ShoppingCart(cart_id="CART-002", customer_id="CUST-456")

        cart2.items.extend(
            [
                CartItem(
                    product_id="PROD-001",
                    product_name="Mouse",
                    quantity=1,
                    unit_price=Decimal("29.99"),
                ),
                CartItem(
                    product_id="PROD-004",
                    product_name="Monitor",
                    quantity=1,
                    unit_price=Decimal("299.99"),
                ),
                CartItem(
                    product_id="PROD-005",
                    product_name="Webcam",
                    quantity=2,
                    unit_price=Decimal("89.99"),
                ),
            ]
        )

        print("All items in cart:")
        for item in cart2.items:
            print(f"  - {item.product_name}: ${item.unit_price:.2f}")
        print()

        monitors = [c for c in cart2.items if c.product_id == "PROD-004"]
        print(f"Items with product PROD-004: {[i.product_name for i in monitors]}")

        expensive = [i for i in cart2.items if i.unit_price > Decimal("50")]
        print(f"Items over $50: {[i.product_name for i in expensive]}")

        webcam = next(i for i in cart2.items if i.id == expensive[1].id)
        print(f"Found by id: {webcam.product_name}")

        missing = next((i for i in cart2.items if i.id == "no-such-item"), None)
        if missing is None:
            print("No item with id 'no-such-item'")
        print()

        print("=" * 60)
        print("Demo completed!")
        print("=" * 60)
