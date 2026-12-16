"""Store an Order and its child entities through the Order repository.

Usage:
    repo = domain.repository_for(Order)
    order = Order(order_id="ORD-001", customer_id="CUST-123")
    order.add_item("PROD-1", 2, D("10.00"))
    repo.add(order)
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, Entity
from protean.fields import (
    Decimal,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    Reference,
    String,
)

domain = Domain()


class Order(Aggregate):
    """A customer's request to buy products."""

    order_id: Identifier(identifier=True)
    customer_id: String(required=True)
    status: String(default="draft")
    items = HasMany("LineItem")
    shipping_address = HasOne("ShippingAddress")

    @property
    def item_count(self) -> int:
        return len(self.items) if self.items else 0

    @property
    def total(self) -> D:
        if not self.items:
            return 0.0
        return sum(item.quantity * item.unit_price for item in self.items)

    def add_item(self, product_id: str, quantity: int, unit_price: D):
        item = LineItem(
            product_id=product_id,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.add_items([item])

    def place(self):
        if not self.items:
            raise ValueError("Cannot place an empty order")
        if not self.shipping_address:
            raise ValueError("Shipping address is required")
        self.status = "placed"


class LineItem(Entity, part_of="Order"):
    """One product line on an order."""

    product_id: String(required=True)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True)

    order = Reference(Order)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price


class ShippingAddress(Entity, part_of="Order"):
    """The address an order ships to."""

    street: String(required=True)
    city: String(required=True)
    zip_code: String(required=True)
    country: String(default="US")

    order = Reference(Order)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Order)

        order = Order(order_id="ORD-001", customer_id="CUST-123")

        order.add_item("PROD-1", 2, D("29.99"))
        order.add_item("PROD-2", 1, D("49.99"))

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
