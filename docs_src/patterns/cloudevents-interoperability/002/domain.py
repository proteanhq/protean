from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import auto

domain = Domain(name="Payments")
domain.config["command_processing"] = "sync"
domain.config["message_processing"] = "sync"

# --8<-- [start:webhook]
from protean.utils.eventing import Message
from protean.utils.globals import current_domain

type PaymentId = str


class Payment(Aggregate):
    payment_id: PaymentId = auto(identifier=True)
    amount: float


class ConfirmPayment(Command, part_of=Payment):
    payment_id: PaymentId
    amount: float


class PaymentWebhookSubscriber(Subscriber, stream="payment-webhooks"):
    def __call__(self, payload: dict) -> None:
        message = Message.from_cloudevent(payload)

        if (
            message.metadata
            and message.metadata.headers.type == "com.stripe.payment.succeeded"
        ):
            current_domain.process(
                ConfirmPayment(
                    payment_id=message.data["payment_intent_id"],
                    amount=message.data["amount"],
                )
            )


# --8<-- [end:webhook]


class PaymentCommandHandler(CommandHandler, part_of=Payment):
    @handle(ConfirmPayment)
    def confirm(self, command: ConfirmPayment):
        current_domain.repository_for(Payment).add(Payment(**command.payload))


domain.init()
