"""Hold LineItem entities in an Order through a HasMany association.

Usage:
    order = Order(customer_id="C123")
    item = LineItem(product_id="P1", product_name="Mug", quantity=2, unit_price=D("50"))
    order.add_line_items([item])
    domain.repository_for(Order).add(order)
"""

from decimal import Decimal as D  # Aliased so it does not clash with the Decimal field.

FOUR_PLACES = D("0.0001")  # The scale of the money fields.

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import Decimal, HasMany, Identifier, Integer, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer order with its line items."""

    order_number: String(required=True, max_length=50, unique=True)
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")

    line_items = HasMany("LineItem")

    @property
    def total_amount(self) -> D:
        return sum((item.total for item in self.line_items), D("0"))

    @property
    def total_quantity(self) -> int:
        return sum(item.quantity for item in self.line_items)

    @property
    def item_count(self) -> int:
        return len(self.line_items)

    def add_item(
        self, product_id: str, product_name: str, quantity: int, unit_price: D
    ):
        item = LineItem(
            product_id=product_id,
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.add_line_items([item])

    def remove_item(self, product_id: str):
        items = self.filter_line_items(product_id=product_id)
        if not items:
            raise ValidationError(
                {"line_items": [f"Product {product_id} not found in order"]}
            )
        self.remove_line_items(items)

    def update_item_quantity(self, product_id: str, new_quantity: int):
        items = self.filter_line_items(product_id=product_id)
        if not items:
            raise ValidationError(
                {"line_items": [f"Product {product_id} not found in order"]}
            )
        items[0].quantity = new_quantity

    def clear_items(self):
        # Copy the list, because removing items changes it.
        self.remove_line_items(list(self.line_items))

    def place(self):
        if not self.line_items:
            raise ValidationError(
                {"line_items": ["Cannot place an order without line items"]}
            )
        self.status = "placed"


@domain.entity(part_of="Order")
class LineItem:
    """One product line of an order."""

    product_id: Identifier(required=True)
    product_name: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True, min_value=0)
    discount_percent: Decimal(precision=5, scale=2, min_value=0, max_value=100, default=0)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price

    @property
    def discount_amount(self) -> D:
        return (self.subtotal * self.discount_percent / D("100")).quantize(FOUR_PLACES)

    @property
    def total(self) -> D:
        return self.subtotal - self.discount_amount

    def apply_discount(self, percent: D):
        self.discount_percent = percent

    def increase_quantity(self, amount: int):
        if amount <= 0:
            raise ValidationError({"quantity": ["Amount must be positive"]})
        self.quantity += amount

    def decrease_quantity(self, amount: int):
        if amount <= 0:
            raise ValidationError({"quantity": ["Amount must be positive"]})
        self.quantity -= amount


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order(
            order_number="ORD-2024-001",
            customer_id="CUST-12345",
        )

        order.add_item("PROD-001", "Laptop", 1, D("999.99"))
        order.add_item("PROD-002", "Mouse", 2, D("29.99"))
        order.add_item("PROD-003", "Keyboard", 1, D("79.99"))

        print(f"Order: {order.order_number}")
        print(f"Customer: {order.customer_id}")
        print(f"Items: {order.item_count}")
        print(f"Total quantity: {order.total_quantity}")
        print(f"Total amount: ${order.total_amount:.2f}")

        print("\nLine items:")
        for item in order.line_items:
            print(f"  - {item.product_name} (x{item.quantity}): ${item.subtotal:.2f}")

        order.line_items[0].apply_discount(D("10"))
        print("\nAfter 10% discount on laptop:")
        print(f"  Subtotal: ${order.line_items[0].subtotal:.2f}")
        print(f"  Discount: ${order.line_items[0].discount_amount:.2f}")
        print(f"  Total: ${order.line_items[0].total:.2f}")

        order.update_item_quantity("PROD-002", 3)
        print("\nAfter updating mouse quantity to 3:")
        print(f"  Total quantity: {order.total_quantity}")
        print(f"  Total amount: ${order.total_amount:.2f}")

        order.remove_item("PROD-003")
        print("\nAfter removing keyboard:")
        print(f"  Items: {order.item_count}")
        print(f"  Total amount: ${order.total_amount:.2f}")

        print(f"\nFirst item's order number: {order.line_items[0].order.order_number}")

        order.place()
        print(f"\nOrder status: {order.status}")
