"""Update an Order from payment gateway webhooks without a command."""

import logging
from decimal import Decimal

from protean import Aggregate, Domain, Subscriber
from protean.fields import field

domain = Domain()
domain.config["message_processing"] = "sync"

logger = logging.getLogger(__name__)


class Order(Aggregate):
    """A customer's order."""

    customer_email: str = field(max_length=200)
    total_amount: Decimal = field(precision=19, scale=4)
    status: str = field(max_length=20, default="pending")
    payment_ref: str | None = field(max_length=100, default=None)

    def confirm_payment(self, payment_ref):
        self.status = "paid"
        self.payment_ref = payment_ref

    def fail_payment(self, reason):
        self.status = "payment_failed"


class PaymentWebhookSubscriber(Subscriber, stream="payment_webhooks"):
    """Translates payment gateway webhooks into Order payment updates."""

    def __call__(self, payload: dict) -> None:
        order_id = payload["orderId"]
        status = payload["paymentStatus"]

        if status == "COMPLETED":
            self._handle_completed(order_id, payload.get("transactionRef", ""))
        elif status == "FAILED":
            self._handle_failed(order_id, payload.get("failureReason", "Unknown"))
        else:
            logger.info("Ignoring payment status: %s for order %s", status, order_id)

    def _handle_completed(self, order_id: str, transaction_ref: str) -> None:
        repo = domain.repository_for(Order)
        order = repo.get(order_id)
        order.confirm_payment(payment_ref=transaction_ref)
        repo.add(order)

    def _handle_failed(self, order_id: str, reason: str) -> None:
        repo = domain.repository_for(Order)
        order = repo.get(order_id)
        order.fail_payment(reason=reason)
        repo.add(order)


domain.init()
