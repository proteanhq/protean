"""Issue commands from a process manager to the Order and Payment aggregates.

Usage:
    from pm_command_issuance import OrderPaymentPM, domain

    domain.init(traverse=False)
    with domain.domain_context():
        pm = OrderPaymentPM(order_id="ORD-001", status="new")
"""

from protean import Domain, current_domain, handle
from protean.fields import Decimal, Identifier, String

domain = Domain(__file__, "ecommerce")


@domain.command(part_of="Payment")
class RequestPayment:
    """Ask for payment of an order."""

    order_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Order")
class CancelOrder:
    """Cancel an order whose payment failed."""

    order_id: Identifier(required=True)


@domain.event(part_of="Order")
class OrderPlaced:
    """An order was placed."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Payment")
class PaymentFailed:
    """Payment for an order failed."""

    payment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    reason: String(required=True)


@domain.aggregate
class Order:
    """A customer's request to buy products."""

    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


@domain.aggregate
class Payment:
    """Money a customer pays for an order."""

    order_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


@domain.process_manager(stream_categories=["ecommerce::order", "ecommerce::payment"])
class OrderPaymentPM:
    """The payment step of one order."""

    order_id: Identifier()
    status: String(default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"
        current_domain.process(
            RequestPayment(order_id=event.order_id, amount=event.total)
        )

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"
        current_domain.process(CancelOrder(order_id=self.order_id))
