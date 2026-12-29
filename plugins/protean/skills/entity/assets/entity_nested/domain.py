"""Nest notes and customizations inside the line items of an Order.

Usage:
    order = Order(order_number="ORD-1", customer_id="C123")
    item = LineItem(product_id="P1", product_name="Mug", quantity=2, unit_price=Decimal("9.99"))
    note = LineItemNote(content="Gift wrap please")
    item.notes.append(note)
    order.line_items.append(item)
    domain.repository_for(Order).add(order)
"""

from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_number: str = field(max_length=50, unique=True)
    customer_id: str
    status: str = field(max_length=20, default="draft")
    placed_at: datetime | None = None

    line_items: list["LineItem"] = field(default_factory=list)

    @property
    def total_amount(self) -> Decimal:
        return sum((item.total for item in self.line_items), Decimal("0"))

    @property
    def total_notes(self) -> int:
        return sum(len(item.notes) for item in self.line_items)

    def get_items_with_notes(self) -> list:
        return [item for item in self.line_items if item.notes]

    def place(self):
        if not self.line_items:
            raise ValueError("Cannot place order without line items")
        self.status = "placed"
        self.placed_at = datetime.now(UTC)


class LineItem(Entity, part_of="Order"):
    """One product line in an order."""

    product_id: str
    product_name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)

    notes: list["LineItemNote"] = field(default_factory=list)

    customizations: list["LineItemCustomization"] = field(default_factory=list)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price

    @property
    def customization_fee(self) -> Decimal:
        return sum((c.price for c in self.customizations), Decimal("0"))

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.customization_fee

    @property
    def has_special_instructions(self) -> bool:
        return len(self.notes) > 0

    def add_note(self, content: str, author: str = "Customer"):
        note = LineItemNote(content=content.strip(), author=author)
        self.notes.append(note)

    def add_customization(
        self, customization_type: str, details: str, price: Decimal = Decimal("0")
    ):
        custom = LineItemCustomization(
            customization_type=customization_type,
            details=details,
            price=price,
        )
        self.customizations.append(custom)


class LineItemNote(Entity, part_of=LineItem):
    """A free-text note on a line item."""

    content: str
    author: str = field(max_length=100, default="Customer")
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @invariant.post
    def content_not_empty(self):
        if not self.content or not self.content.strip():
            raise ValidationError({"content": ["Note content cannot be empty"]})

    @property
    def preview(self) -> str:
        if len(self.content) <= 50:
            return self.content
        return self.content[:47] + "..."


class LineItemCustomization(Entity, part_of=LineItem):
    """An option on a line item, such as engraving, color or size."""

    customization_type: str = field(max_length=50)
    details: str
    price: Decimal = field(precision=19, scale=4, min_value=0, default=Decimal(0))

    @invariant.post
    def customization_type_not_empty(self):
        if not self.customization_type or not self.customization_type.strip():
            raise ValidationError(
                {"customization_type": ["Customization type cannot be empty"]}
            )

    @property
    def description(self) -> str:
        fee_text = f" (+${self.price:.2f})" if self.price > 0 else ""
        return f"{self.customization_type}: {self.details}{fee_text}"


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(
            order_number="ORD-2024-001",
            customer_id="CUST-12345",
        )

        item1 = LineItem(
            product_id="PROD-001",
            product_name="Custom T-Shirt",
            quantity=2,
            unit_price=Decimal("29.99"),
        )

        item1.add_note("Please use soft fabric", "Customer")
        item1.add_note("Gift wrap this item", "Customer")

        item1.add_customization("Color", "Navy Blue")
        item1.add_customization("Size", "Large")
        item1.add_customization("Engraving", "Happy Birthday!", Decimal("5.99"))

        item2 = LineItem(
            product_id="PROD-002",
            product_name="Coffee Mug",
            quantity=1,
            unit_price=Decimal("15.99"),
        )
        item2.add_customization("Text", "World's Best Developer", Decimal("3.99"))

        order.line_items.extend([item1, item2])

        print(f"Order: {order.order_number}")
        print(f"Customer: {order.customer_id}")
        print(f"Status: {order.status}")
        print(f"Total notes: {order.total_notes}")

        print("\nLine Items:")
        for item in order.line_items:
            print(f"\n  {item.product_name} (x{item.quantity})")
            print(f"    Base price: ${item.subtotal:.2f}")
            print(f"    Customization fees: ${item.customization_fee:.2f}")
            print(f"    Total: ${item.total:.2f}")

            if item.notes:
                print(f"    Notes ({len(item.notes)}):")
                for note in item.notes:
                    print(f"      - {note.preview} (by {note.author})")

            if item.customizations:
                print(f"    Customizations ({len(item.customizations)}):")
                for custom in item.customizations:
                    print(f"      - {custom.description}")

        print(f"\nOrder Total: ${order.total_amount:.2f}")

        items_with_notes = order.get_items_with_notes()
        print(f"\nItems with special instructions: {len(items_with_notes)}")

        if order.line_items and order.line_items[0].notes:
            first_note = order.line_items[0].notes[0]
            print(
                f"\nFirst note belongs to line item: {first_note.line_item.product_name}"
            )

        order.place()
        print(f"\nOrder placed at: {order.placed_at}")
        print(f"Order status: {order.status}")
