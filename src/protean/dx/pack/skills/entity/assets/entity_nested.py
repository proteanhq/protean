"""Nest notes and customizations inside the line items of an Order.

Usage:
    order = Order(order_number="ORD-1", customer_id="C123")
    item = LineItem(product_id="P1", product_name="Mug", quantity=2, unit_price=D("9.99"))
    note = LineItemNote(content="Gift wrap please")
    item.add_notes([note])
    order.add_line_items([item])
    domain.repository_for(Order).add(order)
"""

from datetime import datetime
from decimal import Decimal as D

from protean import Domain, invariant
from protean.exceptions import ValidationError
from protean.fields import DateTime, Decimal, HasMany, Identifier, Integer, String, Text

domain = Domain()


@domain.aggregate
class Order:
    """A customer order with line items."""

    order_number: String(required=True, max_length=50, unique=True)
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    placed_at: DateTime()

    line_items = HasMany("LineItem")

    @property
    def total_amount(self) -> D:
        return sum((item.total for item in self.line_items), D("0"))

    @property
    def total_notes(self) -> int:
        return sum(len(item.notes) for item in self.line_items)

    def get_items_with_notes(self) -> list:
        return [item for item in self.line_items if item.notes]

    def place(self):
        if not self.line_items:
            raise ValueError("Cannot place order without line items")
        self.status = "placed"
        self.placed_at = datetime.now()


@domain.entity(part_of="Order")
class LineItem:
    """A product line in an order, with its notes and customizations."""

    product_id: Identifier(required=True)
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True, min_value=0)

    notes = HasMany("LineItemNote")

    customizations = HasMany("LineItemCustomization")

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price

    @property
    def customization_fee(self) -> D:
        return sum((c.price for c in self.customizations), D("0"))

    @property
    def total(self) -> D:
        return self.subtotal + self.customization_fee

    @property
    def has_special_instructions(self) -> bool:
        return len(self.notes) > 0

    def add_note(self, content: str, author: str = "Customer"):
        note = LineItemNote(content=content.strip(), author=author)
        self.add_notes([note])

    def add_customization(
        self, customization_type: str, details: str, price: D = D("0")
    ):
        custom = LineItemCustomization(
            customization_type=customization_type,
            details=details,
            price=price,
        )
        self.add_customizations([custom])


@domain.entity(part_of=LineItem)
class LineItemNote:
    """A free-text note on a line item."""

    content: Text(required=True)
    author: String(max_length=100, default="Customer")
    created_at: DateTime(default=datetime.now)

    @invariant.post
    def content_not_empty(self):
        if not self.content or not self.content.strip():
            raise ValidationError({"content": ["Note content cannot be empty"]})

    @property
    def preview(self) -> str:
        if len(self.content) <= 50:
            return self.content
        return self.content[:47] + "..."


@domain.entity(part_of=LineItem)
class LineItemCustomization:
    """A line item option such as engraving, color or size, with an optional fee."""

    customization_type: String(required=True, max_length=50)
    details: Text(required=True)
    price: Decimal(precision=19, scale=4, default=0, min_value=0)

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


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order(
            order_number="ORD-2024-001",
            customer_id="CUST-12345",
        )

        item1 = LineItem(
            product_id="PROD-001",
            product_name="Custom T-Shirt",
            quantity=2,
            unit_price=D("29.99"),
        )

        item1.add_note("Please use soft fabric", "Customer")
        item1.add_note("Gift wrap this item", "Customer")

        item1.add_customization("Color", "Navy Blue")
        item1.add_customization("Size", "Large")
        item1.add_customization("Engraving", "Happy Birthday!", D("5.99"))

        item2 = LineItem(
            product_id="PROD-002",
            product_name="Coffee Mug",
            quantity=1,
            unit_price=D("15.99"),
        )
        item2.add_customization("Text", "World's Best Developer", D("3.99"))

        order.add_line_items([item1, item2])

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
