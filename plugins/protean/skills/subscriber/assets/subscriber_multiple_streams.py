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
    tracking_number: String()

    def mark_paid(self):
        self.status = "PAID"

    def mark_shipped(self, tracking_number: str):
        self.status = "SHIPPED"
        self.tracking_number = tracking_number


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


@domain.subscriber(stream="shipping_updates", broker="default")
class ShippingUpdateSubscriber:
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


if __name__ == "__main__":
    domain.init(traverse=False)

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
