"""Update an Order from payment gateway webhooks without a command."""

import logging

from protean import Domain
from protean.fields import Decimal, String

domain = Domain(__name__)
domain.config["message_processing"] = "sync"

logger = logging.getLogger(__name__)


@domain.aggregate
class Order:
    """A customer order and its payment status."""

    customer_email: String(required=True, max_length=200)
    total_amount: Decimal(precision=19, scale=4, required=True)
    status: String(default="pending")
    payment_ref: String(max_length=100)

    def confirm_payment(self, payment_ref):
        self.status = "paid"
        self.payment_ref = payment_ref

    def fail_payment(self, reason):
        self.status = "payment_failed"


@domain.subscriber(stream="payment_webhooks")
class PaymentWebhookSubscriber:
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
