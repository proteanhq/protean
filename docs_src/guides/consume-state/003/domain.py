# --8<-- [start:full]
import logging

from protean import Aggregate, Domain, Subscriber
from protean.fields import auto, field

logger = logging.getLogger(__name__)

domain = Domain()
domain.config["message_processing"] = "sync"


type PaymentId = str


class Payment(Aggregate):
    payment_id: PaymentId = auto(identifier=True)
    order_id: str
    amount: float
    status: str = field(choices=["PENDING", "CONFIRMED", "FAILED"], default="PENDING")

    def confirm(self):
        self.status = "CONFIRMED"


class PaymentConfirmationSubscriber(Subscriber, stream="payment_gateway"):  # (1)
    """Consumes payment confirmation messages from an external payment gateway."""

    def __call__(self, payload: dict) -> None:  # (2)
        order_id = payload["order_id"]

        repo = domain.repository_for(Payment)
        payment = repo.find_by(order_id=order_id)
        payment.confirm()  # (3)
        repo.add(payment)


domain.init()

if __name__ == "__main__":
    with domain.domain_context():
        # Create a pending payment
        payment = Payment(order_id="order-123", amount=49.99)
        domain.repository_for(Payment).add(payment)

        # Simulate an external payment gateway publishing a confirmation
        domain.brokers["default"].publish(
            "payment_gateway",
            {"order_id": "order-123", "transaction_id": "txn-789"},
        )

        # Verify payment was confirmed by the subscriber
        updated = domain.repository_for(Payment).get(payment.payment_id)
        print(f"Payment status: {updated.status}")
        assert updated.status == "CONFIRMED"
        print("Payment confirmed successfully!")
# --8<-- [end:full]
