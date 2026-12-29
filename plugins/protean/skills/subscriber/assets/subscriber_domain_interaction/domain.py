"""Update an Order aggregate from a payment gateway message.

Usage:
    domain.brokers["default"].publish(
        "payment_gateway",
        {"order_id": str(order.id), "status": "SUCCESS", "transaction_id": "txn-42"},
    )
    # PaymentWebhookSubscriber marks the order paid.
"""

import logging
from decimal import Decimal

from protean import Aggregate, Domain, Subscriber
from protean.fields import field

domain = Domain()
domain.config["message_processing"] = "sync"

logger = logging.getLogger(__name__)


class Order(Aggregate):
    """A customer's request to buy products."""

    customer_email: str = field(max_length=255)
    total_amount: Decimal = field(precision=19, scale=4)
    status: str = field(
        max_length=20,
        choices=["PENDING", "PAID", "SHIPPED", "CANCELLED"],
        default="PENDING",
    )

    def mark_paid(self):
        if self.status != "PENDING":
            raise ValueError(f"Cannot mark order as paid in '{self.status}' status")
        self.status = "PAID"


class PaymentWebhookSubscriber(Subscriber, stream="payment_gateway"):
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


domain.init()


if __name__ == "__main__":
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
