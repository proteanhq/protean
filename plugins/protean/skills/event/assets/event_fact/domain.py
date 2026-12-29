"""Enable fact events on an Order aggregate.

Usage:
    with domain.domain_context():
        order = Order(customer_id="CUST-123", total=Money(amount=99.99))
        domain.repository_for(Order).add(order)

        stream = f"{Order.meta_.stream_category}-fact-{order.id}"
        fact = domain.event_store.read_last_message(stream).to_domain_object()
        # fact is an OrderFactEvent carrying every Order field
"""

from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Domain, Entity, Event, ValueObject
from protean.fields import field

domain = Domain(name="Shop")


class Money(ValueObject):
    """An amount of money in one currency."""

    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")


class Address(ValueObject):
    """A postal address."""

    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    postal_code: str = field(max_length=20)
    country: str = field(max_length=50)


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str = field(max_length=36)
    placed_at: datetime


class OrderShipped(Event, part_of="Order"):
    """An order was shipped."""

    __version__ = 1

    order_id: str = field(identifier=True, max_length=36)
    shipped_at: datetime
    tracking_number: str = field(max_length=50)


class Order(Aggregate, fact_events=True):
    """A customer's request to buy products."""

    customer_id: str = field(max_length=36)
    status: str = field(max_length=20, default="draft")
    items: list["OrderItem"] = field(default_factory=list)
    total: Money | None = None
    shipping_address: Address | None = None
    placed_at: datetime | None = None
    shipped_at: datetime | None = None
    tracking_number: str | None = field(max_length=50, default=None)

    def place(self) -> None:
        self.status = "placed"
        self.placed_at = datetime.now(UTC)
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                placed_at=self.placed_at,
            )
        )

    def ship(self, tracking_number: str) -> None:
        self.status = "shipped"
        self.shipped_at = datetime.now(UTC)
        self.tracking_number = tracking_number
        self.raise_(
            OrderShipped(
                order_id=self.id,
                shipped_at=self.shipped_at,
                tracking_number=tracking_number,
            )
        )


class OrderItem(Entity, part_of=Order):
    """A product line in an order."""

    product_id: str = field(max_length=36)
    name: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(
            customer_id="CUST-67890",
            items=[
                OrderItem(
                    product_id="PROD-001",
                    name="Wireless Mouse",
                    quantity=2,
                    unit_price=29.99,
                ),
                OrderItem(
                    product_id="PROD-002",
                    name="USB Keyboard",
                    quantity=1,
                    unit_price=49.99,
                ),
            ],
            total=Money(amount=109.97, currency="USD"),
            shipping_address=Address(
                street="456 Market St",
                city="San Francisco",
                state="CA",
                postal_code="94102",
                country="USA",
            ),
        )
        order.place()

        repo = domain.repository_for(Order)
        repo.add(order)

        order = repo.get(order.id)
        order.ship("TRK-999888")
        repo.add(order)

        stream = f"{Order.meta_.stream_category}-fact-{order.id}"
        messages = list(domain.event_store.read_all(stream))
        print(f"Fact events in {stream}: {len(messages)}")

        latest = messages[-1].to_domain_object()
        print(f"  Event: {latest.__class__.__name__}")
        print(f"  Status: {latest.status}")
        print(f"  Items: {len(latest.items)} items")
        print(f"  Total: {latest.total.amount} {latest.total.currency}")
        print(f"  Shipping city: {latest.shipping_address.city}")
        print(f"  Tracking number: {latest.tracking_number}")
