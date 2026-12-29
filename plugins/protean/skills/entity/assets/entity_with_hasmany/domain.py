"""Hold a list of LineItem entities in an Order.

Usage:
    order = Order(order_number="ORD-1", customer_id="C123")
    item = LineItem(product_id="P1", product_name="Mug", quantity=2, unit_price=Decimal("50"))
    order.line_items.append(item)
    domain.repository_for(Order).add(order)
"""

from decimal import Decimal

FOUR_PLACES = Decimal("0.0001")  # The scale of the money fields.

from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_number: str = field(max_length=50, unique=True)
    customer_id: str
    status: str = field(max_length=20, default="draft")

    line_items: list["LineItem"] = field(default_factory=list)

    @property
    def total_amount(self) -> Decimal:
        return sum((item.total for item in self.line_items), Decimal("0"))

    @property
    def total_quantity(self) -> int:
        return sum(item.quantity for item in self.line_items)

    @property
    def item_count(self) -> int:
        return len(self.line_items)

    def add_item(
        self, product_id: str, product_name: str, quantity: int, unit_price: Decimal
    ):
        item = LineItem(
            product_id=product_id,
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.line_items.append(item)

    def remove_item(self, product_id: str):
        items = [c for c in self.line_items if c.product_id == product_id]
        if not items:
            raise ValidationError(
                {"line_items": [f"Product {product_id} not found in order"]}
            )
        for item in items:
            self.line_items.remove(item)

    def update_item_quantity(self, product_id: str, new_quantity: int):
        items = [c for c in self.line_items if c.product_id == product_id]
        if not items:
            raise ValidationError(
                {"line_items": [f"Product {product_id} not found in order"]}
            )
        items[0].quantity = new_quantity

    def clear_items(self):
        self.line_items.clear()

    def place(self):
        if not self.line_items:
            raise ValidationError(
                {"line_items": ["Cannot place an order without line items"]}
            )
        self.status = "placed"


class LineItem(Entity, part_of="Order"):
    """One product line of an order."""

    product_id: str
    product_name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)
    discount_percent: Decimal = field(
        precision=5, scale=2, min_value=0, max_value=100, default=Decimal(0)
    )

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price

    @property
    def discount_amount(self) -> Decimal:
        return (self.subtotal * self.discount_percent / Decimal("100")).quantize(
            FOUR_PLACES
        )

    @property
    def total(self) -> Decimal:
        return self.subtotal - self.discount_amount

    def apply_discount(self, percent: Decimal):
        self.discount_percent = percent

    def increase_quantity(self, amount: int):
        if amount <= 0:
            raise ValidationError({"quantity": ["Amount must be positive"]})
        self.quantity += amount

    def decrease_quantity(self, amount: int):
        if amount <= 0:
            raise ValidationError({"quantity": ["Amount must be positive"]})
        self.quantity -= amount


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(
            order_number="ORD-2024-001",
            customer_id="CUST-12345",
        )

        order.add_item("PROD-001", "Laptop", 1, Decimal("999.99"))
        order.add_item("PROD-002", "Mouse", 2, Decimal("29.99"))
        order.add_item("PROD-003", "Keyboard", 1, Decimal("79.99"))

        print(f"Order: {order.order_number}")
        print(f"Customer: {order.customer_id}")
        print(f"Items: {order.item_count}")
        print(f"Total quantity: {order.total_quantity}")
        print(f"Total amount: ${order.total_amount:.2f}")

        print("\nLine items:")
        for item in order.line_items:
            print(f"  - {item.product_name} (x{item.quantity}): ${item.subtotal:.2f}")

        order.line_items[0].apply_discount(Decimal("10"))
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
