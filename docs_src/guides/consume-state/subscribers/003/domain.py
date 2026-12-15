import logging

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain

logger = logging.getLogger(__name__)

domain = Domain(name="Payments", config={"command_processing": "sync"})


class Payment(Aggregate):
    order_id: Identifier(required=True)
    status: String(max_length=20, required=True)
    amount: Float(required=True)


class RecordPayment(Command, part_of=Payment):
    order_id: Identifier(required=True)
    status: String(max_length=20, required=True)
    amount: Float(required=True)


class PaymentCommandHandler(CommandHandler, part_of=Payment):
    @handle(RecordPayment)
    def record(self, command: RecordPayment) -> None:
        current_domain.repository_for(Payment).add(
            Payment(
                order_id=command.order_id,
                status=command.status,
                amount=command.amount,
            )
        )


# --8<-- [start:subscriber]
class PaymentWebhookSubscriber(Subscriber, stream="payments"):
    REQUIRED_FIELDS = ("order_id", "status", "amount")

    def __call__(self, payload: dict) -> None:
        # Validate required fields
        missing = [f for f in self.REQUIRED_FIELDS if f not in payload]
        if missing:
            logger.warning(f"Missing fields {missing}, skipping message")
            return

        # Validate types. bool is a subclass of int, so reject it first.
        amount = payload["amount"]
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            logger.warning(f"Invalid amount type: {type(amount)}")
            return

        # Safe to process
        current_domain.process(
            RecordPayment(
                order_id=payload["order_id"],
                status=payload["status"],
                amount=amount,
            )
        )


# --8<-- [end:subscriber]

domain.init()
