"""Deliver upcast events to an event handler and a projector.

Usage:
    from upcaster_with_event_handler.domain import domain, Order, OrderPlaced

    with domain.domain_context():
        order = Order.place(order_id="ORD-1", total=Decimal("99.99"), currency="USD")
"""

from decimal import Decimal

from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    Upcaster,
    handle,
)
from protean.core.aggregate import apply
from protean.fields import auto, field

domain = Domain()

# When the unit of work commits, handlers run in-process, as in a test.
domain.config["event_processing"] = "sync"


class OrderPlaced(Event, part_of="Order"):
    """Raised when an order is placed."""

    __version__ = 2

    order_id: str
    total: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)


class OrderShipped(Event, part_of="Order"):
    """Raised when an order is shipped."""

    order_id: str
    tracking_number: str = field(max_length=50)


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    """Carries the v1 amount over as the total, in USD for every order before v2."""

    def upcast(self, data: dict) -> dict:
        data["total"] = data.pop("amount")
        data["currency"] = "USD"
        return data


class Order(Aggregate, event_sourced=True):
    """A customer's request to buy products."""

    order_id: str = auto(identifier=True)
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
    currency: str = field(max_length=3, default="USD")
    status: str = field(max_length=20, default="DRAFT")
    tracking_number: str | None = field(max_length=50, default=None)

    @classmethod
    def place(cls, order_id, total, currency="USD"):
        order = cls(order_id=order_id, total=total, currency=currency)
        order.raise_(OrderPlaced(order_id=order_id, total=total, currency=currency))
        return order

    def ship(self, tracking_number):
        if self.status == "SHIPPED":
            raise ValueError("Order is already shipped")
        self.raise_(
            OrderShipped(order_id=self.order_id, tracking_number=tracking_number)
        )

    @apply
    def on_placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.total = event.total
        self.currency = event.currency
        self.status = "PLACED"

    @apply
    def on_shipped(self, event: OrderShipped):
        self.status = "SHIPPED"
        self.tracking_number = event.tracking_number


class OrderAnalyticsHandler(EventHandler, part_of=Order):
    """Prints order activity for analytics."""

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        print(
            f"Analytics: Order {event.order_id} placed for {event.total} {event.currency}"
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        print(f"Analytics: Order {event.order_id} shipped with {event.tracking_number}")


class OrderSummary(Projection):
    """A read model of each order's total and shipping state."""

    order_id: str = field(identifier=True, max_length=36)
    total: Decimal | None = field(precision=19, scale=4, default=None)
    currency: str | None = field(max_length=3, default=None)
    status: str | None = field(max_length=20, default=None)
    tracking_number: str | None = field(max_length=50, default=None)


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    """Writes OrderSummary records from Order events."""

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        domain.repository_for(OrderSummary).add(
            OrderSummary(
                order_id=event.order_id,
                total=event.total,
                currency=event.currency,
                status="PLACED",
            )
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = domain.repository_for(OrderSummary)
        summary = repo.get(event.order_id)
        summary.tracking_number = event.tracking_number
        summary.status = "SHIPPED"
        repo.add(summary)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order.place(order_id="ORD-1", total=Decimal("149.99"), currency="EUR")
        print(f"\nOrder placed: {order.order_id}, status={order.status}")

        order.ship(tracking_number="TRACK-12345")
        print(f"Order shipped: tracking={order.tracking_number}")
