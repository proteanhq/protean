"""Store an Order and its child entities through the Order repository.

Usage:
    repo = domain.repository_for(Order)
    order = Order(order_id="ORD-001", customer_id="CUST-123")
    order.add_item("PROD-1", 2, Decimal("10.00"))
    repo.add(order)
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import auto, field

domain = Domain()


class Order(Aggregate):
    """A customer's request to buy products."""

    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")
    items: list["LineItem"] = field(default_factory=list)
    shipping_address: "ShippingAddress | None" = None

    @property
    def item_count(self) -> int:
        return len(self.items) if self.items else 0

    @property
    def total(self) -> Decimal:
        if not self.items:
            return 0.0
        return sum(item.quantity * item.unit_price for item in self.items)

    def add_item(self, product_id: str, quantity: int, unit_price: Decimal):
        item = LineItem(
            product_id=product_id,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.items.append(item)

    def place(self):
        if not self.items:
            raise ValueError("Cannot place an empty order")
        if not self.shipping_address:
            raise ValueError("Shipping address is required")
        self.status = "placed"


class LineItem(Entity, part_of="Order"):
    """One product line on an order."""

    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price


class ShippingAddress(Entity, part_of="Order"):
    """The address an order ships to."""

    street: str = field(max_length=200)
    city: str = field(max_length=100)
    zip_code: str = field(max_length=20)
    country: str = field(max_length=50, default="US")


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Order)

        order = Order(order_id="ORD-001", customer_id="CUST-123")

        order.add_item("PROD-1", 2, Decimal("29.99"))
        order.add_item("PROD-2", 1, Decimal("49.99"))

        order.shipping_address = ShippingAddress(
            street="123 Main St",
            city="Springfield",
            zip_code="62704",
        )

        repo.add(order)
        print(
            f"Persisted order with {order.item_count} items, total=${order.total:.2f}"
        )

        loaded = repo.get("ORD-001")
        print(
            f"Loaded order: {loaded.item_count} items, address={loaded.shipping_address.city}"
        )
