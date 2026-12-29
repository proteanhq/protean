"""Fulfil an order across Order, Payment and Shipping with a process manager.

Usage:
    from pm_basic.domain import OrderFulfillmentPM, domain

    with domain.domain_context():
        pm = OrderFulfillmentPM(order_id="ORD-001", status="new")
"""

from decimal import Decimal

from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.fields import field

domain = Domain(name="ecommerce")


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    order_id: str
    customer_id: str
    total: Decimal = field(precision=19, scale=4)


class PaymentConfirmed(Event, part_of="Payment"):
    """Payment for an order was confirmed."""

    payment_id: str
    order_id: str
    amount: Decimal = field(precision=19, scale=4)


class PaymentFailed(Event, part_of="Payment"):
    """Payment for an order failed."""

    payment_id: str
    order_id: str
    reason: str = field(max_length=200)


class ShipmentDelivered(Event, part_of="Shipping"):
    """A shipment reached the customer."""

    order_id: str


class Order(Aggregate):
    """A customer's request to buy products."""

    customer_id: str
    total: Decimal = field(precision=19, scale=4)
    status: str = field(max_length=20, default="new")


class Payment(Aggregate):
    """Money a customer pays for an order."""

    order_id: str
    amount: Decimal = field(precision=19, scale=4)


class Shipping(Aggregate):
    """The delivery of an order to its customer."""

    order_id: str


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "ecommerce::order",
        "ecommerce::payment",
        "ecommerce::shipping",
    ],
):
    """The fulfilment of one order, from placement through payment to delivery."""

    order_id: str | None = None
    payment_id: str | None = None
    status: str = field(max_length=20, default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.payment_id = event.payment_id
        self.status = "awaiting_shipment"

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"

    @handle(ShipmentDelivered, correlate="order_id")
    def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
        self.status = "completed"
        self.mark_as_complete()


domain.init()
