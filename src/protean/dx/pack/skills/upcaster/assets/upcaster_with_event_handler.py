"""Deliver upcast events to an event handler and a projector.

Usage:
    from upcaster_with_event_handler import domain, Order, OrderPlaced

    domain.init(traverse=False)
    with domain.domain_context():
        order = Order.place(order_id="ORD-1", total=D("99.99"), currency="USD")
"""

from decimal import Decimal as D

from protean import Domain, handle
from protean.core.aggregate import apply
from protean.core.upcaster import BaseUpcaster
from protean.fields import Decimal, Identifier, String

domain = Domain()

# When the unit of work commits, handlers run in-process, as in a test.
domain.config["event_processing"] = "sync"


@domain.event(part_of="Order")
class OrderPlaced:
    """Raised when an order is placed."""

    __version__ = 2

    order_id = Identifier(required=True)
    total = Decimal(precision=19, scale=4, required=True)
    currency = String(required=True)


@domain.event(part_of="Order")
class OrderShipped:
    """Raised when an order is shipped."""

    order_id = Identifier(required=True)
    tracking_number = String(required=True)


@domain.upcaster(event_type=OrderPlaced, from_version=1, to_version=2)
class UpcastOrderPlacedV1ToV2(BaseUpcaster):
    """Carries the v1 amount over as the total, in USD for every order before v2."""

    def upcast(self, data: dict) -> dict:
        data["total"] = data.pop("amount")
        data["currency"] = "USD"
        return data


@domain.aggregate(event_sourced=True)
class Order:
    """A customer's request to buy products."""

    order_id = Identifier(identifier=True)
    total = Decimal(precision=19, scale=4, default=0)
    currency = String(default="USD")
    status = String(default="DRAFT")
    tracking_number = String()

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


@domain.event_handler(part_of=Order)
class OrderAnalyticsHandler:
    """Prints order activity for analytics."""

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        print(
            f"Analytics: Order {event.order_id} placed for {event.total} {event.currency}"
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        print(f"Analytics: Order {event.order_id} shipped with {event.tracking_number}")


@domain.projection
class OrderSummary:
    """A read model of each order's total and shipping state."""

    order_id = Identifier(identifier=True)
    total = Decimal(precision=19, scale=4)
    currency = String()
    status = String()
    tracking_number = String()


@domain.projector(projector_for=OrderSummary, aggregates=[Order])
class OrderSummaryProjector:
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


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order.place(order_id="ORD-1", total=D("149.99"), currency="EUR")
        print(f"\nOrder placed: {order.order_id}, status={order.status}")

        order.ship(tracking_number="TRACK-12345")
        print(f"Order shipped: tracking={order.tracking_number}")
