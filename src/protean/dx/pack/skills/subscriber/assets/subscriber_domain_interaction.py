"""Update an Order aggregate from a payment gateway message.

Usage:
    domain.brokers["default"].publish(
        "payment_gateway",
        {"order_id": str(order.id), "status": "SUCCESS", "transaction_id": "txn-42"},
    )
    # PaymentWebhookSubscriber marks the order paid.
"""

import logging

from protean import Domain
from protean.fields import Decimal, String

domain = Domain()
domain.config["message_processing"] = "sync"

logger = logging.getLogger(__name__)


@domain.aggregate
class Order:
    """A customer's request to buy products."""

    customer_email: String(max_length=255, required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)
    status: String(
        choices=["PENDING", "PAID", "SHIPPED", "CANCELLED"], default="PENDING"
    )

    def mark_paid(self):
        if self.status != "PENDING":
            raise ValueError(f"Cannot mark order as paid in '{self.status}' status")
        self.status = "PAID"


@domain.subscriber(stream="payment_gateway")
class PaymentWebhookSubscriber:
    """Marks an order paid when the payment gateway reports success."""

    def __call__(self, payload: dict) -> None:
        order_id = payload["order_id"]
        status = payload["status"]

        if status == "SUCCESS":
            repo = domain.repository_for(Order)
            order = repo.get(order_id)
            order.mark_paid()
            repo.add(order)

            logger.info("Order %s marked as paid", order_id)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order(customer_email="alice@example.com", total_amount=149.99)
        domain.repository_for(Order).add(order)
        print(f"Order created: {order.id} (status: {order.status})")

        domain.brokers["default"].publish(
            "payment_gateway",
            {
                "order_id": str(order.id),
                "status": "SUCCESS",
                "transaction_id": "txn-42",
            },
        )

        updated = domain.repository_for(Order).get(order.id)
        print(f"After payment webhook: status={updated.status}")
        assert updated.status == "PAID"
        print("Order payment confirmed successfully!")
