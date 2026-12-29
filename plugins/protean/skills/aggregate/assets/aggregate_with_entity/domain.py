"""Define an Order aggregate that holds one entity and a list of entities.

Usage:
    order = Order(customer_id="C123")
    order.line_items.append(LineItem(product_id="P1", quantity=2, unit_price="50.00"))
    domain.repository_for(Order).add(order)
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    customer_id: str
    status: str = field(max_length=20, default="draft")
    line_items: list["LineItem"] = field(default_factory=list)
    shipping_info: "ShippingInfo | None" = None

    @property
    def total_amount(self) -> Decimal:
        return sum((item.subtotal for item in self.line_items), Decimal("0"))

    def place_order(self):
        if not self.line_items:
            raise ValueError("Cannot place an order without line items")
        self.status = "placed"


class LineItem(Entity, part_of="Order"):
    """One product on an order."""

    product_id: str = field(max_length=50)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price


class ShippingInfo(Entity, part_of="Order"):
    """The address an order ships to."""

    address: str = field(max_length=500)
    city: str = field(max_length=100)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50, default="USA")


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(customer_id="CUST-12345")

        item1 = LineItem(product_id="PROD-001", quantity=2, unit_price="29.99")
        item2 = LineItem(product_id="PROD-002", quantity=1, unit_price="49.99")
        order.line_items.extend([item1, item2])

        shipping = ShippingInfo(
            address="123 Main St",
            city="San Francisco",
            postal_code="94102",
            country="USA",
        )
        order.shipping_info = shipping

        print(f"Order ID: {order.id}")
        print(f"Customer: {order.customer_id}")
        print(f"Line items: {len(order.line_items)}")
        print(f"Total amount: ${order.total_amount:.2f}")
        print(f"Shipping to: {order.shipping_info.city}, {order.shipping_info.country}")

        print(f"First item's order ID: {item1.order_id}")

        order.place_order()
        print(f"Order status: {order.status}")
