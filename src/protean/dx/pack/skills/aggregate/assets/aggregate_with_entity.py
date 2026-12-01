"""Define an Order aggregate that holds entities through HasOne and HasMany.

Usage:
    order = Order(customer_id="C123")
    order.add_line_items(LineItem(product_id="P1", quantity=2, unit_price="50.00"))
    domain.repository_for(Order).add(order)
"""

from decimal import Decimal as D

from protean import Domain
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


@domain.aggregate
class Order:
    """A customer's order, with its line items and shipping details."""

    customer_id: Identifier(required=True)
    status: String(max_length=20, default="draft")
    line_items = HasMany("LineItem")
    shipping_info = HasOne("ShippingInfo")

    @property
    def total_amount(self) -> D:
        return sum((item.subtotal for item in self.line_items), D("0"))

    def place_order(self):
        if not self.line_items:
            raise ValueError("Cannot place an order without line items")
        self.status = "placed"


@domain.entity(part_of="Order")
class LineItem:
    """A product and quantity on an order."""

    product_id: String(required=True, max_length=50)
    quantity: Integer(required=True, min_value=1)
    unit_price: Decimal(precision=19, scale=4, required=True)
    order = Reference(Order)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price


@domain.entity(part_of="Order")
class ShippingInfo:
    """The address an order ships to."""

    address: String(required=True, max_length=500)
    city: String(required=True, max_length=100)
    postal_code: String(required=True, max_length=20)
    country: String(max_length=50, default="USA")
    order = Reference(Order)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order(customer_id="CUST-12345")

        item1 = LineItem(product_id="PROD-001", quantity=2, unit_price="29.99")
        item2 = LineItem(product_id="PROD-002", quantity=1, unit_price="49.99")
        order.add_line_items([item1, item2])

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
