"""Confirm a Payment when the payment gateway publishes a message.

Usage:
    domain.brokers["default"].publish(
        "payment_gateway",
        {"order_id": "ORD-001", "transaction_id": "txn-789"},
    )
    # Protean calls PaymentConfirmationSubscriber with the payload as a dict.
"""

from protean import Domain
from protean.fields import Decimal, Identifier, String

domain = Domain()
domain.config["message_processing"] = "sync"


@domain.aggregate
class Payment:
    """A customer's payment for an order."""

    order_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)
    status: String(choices=["PENDING", "CONFIRMED", "FAILED"], default="PENDING")

    def confirm(self):
        self.status = "CONFIRMED"


@domain.subscriber(stream="payment_gateway")
class PaymentConfirmationSubscriber:
    """Confirms the payment for each order the gateway reports as paid."""

    def __call__(self, payload: dict) -> None:
        order_id = payload["order_id"]

        repo = domain.repository_for(Payment)
        payment = repo.find_by(order_id=order_id)
        payment.confirm()
        repo.add(payment)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        payment = Payment(order_id="order-123", amount=49.99)
        domain.repository_for(Payment).add(payment)

        domain.brokers["default"].publish(
            "payment_gateway",
            {"order_id": "order-123", "transaction_id": "txn-789"},
        )

        updated = domain.repository_for(Payment).get(payment.id)
        print(f"Payment status: {updated.status}")
        assert updated.status == "CONFIRMED"
        print("Payment confirmed successfully!")
