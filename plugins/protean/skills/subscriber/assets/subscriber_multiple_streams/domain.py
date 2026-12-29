"""Consume two external streams with one subscriber each.

Usage:
    domain.brokers["default"].publish(
        "payment_gateway", {"order_id": str(order.id), "status": "SUCCESS"}
    )
    domain.brokers["default"].publish(
        "shipping_updates", {"order_id": str(order.id), "tracking_number": "TRK-123"}
    )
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
    tracking_number: str | None = field(max_length=50, default=None)

    def mark_paid(self):
        self.status = "PAID"

    def mark_shipped(self, tracking_number: str):
        self.status = "SHIPPED"
        self.tracking_number = tracking_number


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


class ShippingUpdateSubscriber(Subscriber, stream="shipping_updates", broker="default"):
    """Marks an order shipped when the logistics provider reports it."""

    def __call__(self, payload: dict) -> None:
        order_id = payload["order_id"]
        tracking_number = payload.get("tracking_number", "")

        repo = domain.repository_for(Order)
        order = repo.get(order_id)
        order.mark_shipped(tracking_number)
        repo.add(order)

        logger.info(
            "Order %s marked as shipped (tracking: %s)", order_id, tracking_number
        )


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(customer_email="alice@example.com", total_amount=149.99)
        domain.repository_for(Order).add(order)
        print(f"Order created: {order.id} (status: {order.status})")

        domain.brokers["default"].publish(
            "payment_gateway",
            {"order_id": str(order.id), "status": "SUCCESS"},
        )
        updated = domain.repository_for(Order).get(order.id)
        print(f"After payment: status={updated.status}")

        domain.brokers["default"].publish(
            "shipping_updates",
            {"order_id": str(order.id), "tracking_number": "TRK-12345"},
        )
        updated = domain.repository_for(Order).get(order.id)
        print(
            f"After shipping: status={updated.status}, tracking={updated.tracking_number}"
        )
