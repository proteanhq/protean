"""Model an event-sourced Order whose line items are child entities.

Usage:
    from es_aggregate_with_entities.domain import Order, domain

    with domain.domain_context():
        order = Order.create(
            order_id="ORD-001",
            customer_id="CUST-123",
            items=[{"product_id": "P1", "description": "Widget", "quantity": 2, "unit_price": 25.0}],
        )
"""

import uuid
from decimal import Decimal

from protean import Aggregate, Domain, Entity, Event, ValueObject
from protean.core.aggregate import apply
from protean.fields import auto, field

domain = Domain()


class Money(ValueObject):
    """An amount of money in a currency."""

    amount: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    currency: str = field(max_length=3, default="USD")


class LineItem(Entity, part_of="Order"):
    """A product line in an order."""

    item_id: str = auto(identifier=True)
    product_id: str = field(max_length=50)
    description: str | None = field(max_length=200, default=None)
    quantity: int = field(min_value=1)
    unit_price: Money

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price.amount


class OrderCreated(Event, part_of="Order"):
    """An order was created."""

    order_id: str
    customer_id: str = field(max_length=50)


class ItemAdded(Event, part_of="Order"):
    """A customer added an item to an order."""

    order_id: str
    item_id: str
    product_id: str = field(max_length=50)
    description: str | None = field(max_length=200, default=None)
    quantity: int
    unit_price: Decimal = field(precision=19, scale=4)


class ItemRemoved(Event, part_of="Order"):
    """A customer removed an item from an order."""

    order_id: str
    item_id: str


class OrderConfirmed(Event, part_of="Order"):
    """An order was confirmed for processing."""

    order_id: str


class Order(Aggregate, event_sourced=True):
    """A customer's request to buy products."""

    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=50)
    status: str = field(max_length=20, default="DRAFT")
    items: list[LineItem] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((item.subtotal for item in self.items), Decimal("0"))

    @classmethod
    def create(cls, order_id, customer_id, items=None):
        order = cls(order_id=order_id, customer_id=customer_id)
        order.raise_(OrderCreated(order_id=order_id, customer_id=customer_id))

        if items:
            for item_data in items:
                order.add_item(**item_data)

        return order

    def add_item(
        self, product_id, description="", quantity=1, unit_price=Decimal("0.00")
    ):
        if self.status != "DRAFT":
            raise ValueError(f"Cannot add items to order in '{self.status}' status")

        item_id = str(uuid.uuid4())
        self.raise_(
            ItemAdded(
                order_id=self.order_id,
                item_id=item_id,
                product_id=product_id,
                description=description,
                quantity=quantity,
                unit_price=unit_price,
            )
        )

    def remove_item(self, item_id):
        if self.status != "DRAFT":
            raise ValueError(
                f"Cannot remove items from order in '{self.status}' status"
            )

        existing = [item for item in self.items if item.item_id == item_id]
        if not existing:
            raise ValueError(f"Item {item_id} not found in order")

        self.raise_(ItemRemoved(order_id=self.order_id, item_id=item_id))

    def confirm(self):
        if self.status != "DRAFT":
            raise ValueError(f"Cannot confirm order in '{self.status}' status")
        if not self.items:
            raise ValueError("Cannot confirm order with no items")
        self.raise_(OrderConfirmed(order_id=self.order_id))

    @apply
    def order_created(self, event: OrderCreated):
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.status = "DRAFT"

    @apply
    def item_added(self, event: ItemAdded):
        item = LineItem(
            item_id=event.item_id,
            product_id=event.product_id,
            description=event.description,
            quantity=event.quantity,
            # The event carries a plain Decimal. LineItem holds the amount as Money.
            unit_price=Money(amount=event.unit_price),
        )
        self.items.append(item)

    @apply
    def item_removed(self, event: ItemRemoved):
        existing = [item for item in self.items if item.item_id == event.item_id]
        if existing:
            self.items.remove(existing[0])

    @apply
    def order_confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order.create(
            order_id="ORD-001",
            customer_id="CUST-123",
            items=[
                {
                    "product_id": "PROD-A",
                    "description": "Widget",
                    "quantity": 2,
                    "unit_price": 25.00,
                },
                {
                    "product_id": "PROD-B",
                    "description": "Gadget",
                    "quantity": 1,
                    "unit_price": 75.00,
                },
            ],
        )

        print(
            f"Order {order.order_id}: {len(order.items)} items, total=${order.total:.2f}"
        )
        print(f"Status: {order.status}")
        print(f"Events: {len(order._events)}")

        order.confirm()
        print(f"After confirm: status={order.status}")
