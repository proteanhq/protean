import datetime

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")
domain.config["command_processing"] = "sync"
domain.config["message_processing"] = "sync"


# --8<-- [start:model]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    status: str = "PENDING"
    payment_id: str | None = None
    amount: float | None = None
    currency: str | None = None
    paid_at: datetime.datetime | None = None


class MarkOrderPaid(Command, part_of=Order):
    order_id: OrderId
    payment_id: str
    amount: float
    currency: str
    paid_at: datetime.datetime


# --8<-- [end:model]


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(MarkOrderPaid)
    def mark_paid(self, command: MarkOrderPaid):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.status = "PAID"
        order.payment_id = command.payment_id
        order.amount = command.amount
        order.currency = command.currency
        order.paid_at = command.paid_at
        repo.add(order)


# --8<-- [start:subscriber]
class PaymentEventsSubscriber(Subscriber, stream="payments"):
    def __call__(self, payload: dict) -> None:
        event_type = payload.get("type")

        if event_type == "PaymentConfirmed":
            current_domain.process(
                MarkOrderPaid(
                    order_id=payload["reference_id"],  # External field name
                    payment_id=payload["transaction_id"],  # Different naming
                    amount=payload["amount"],
                    currency=payload["currency_code"],  # Different naming
                    paid_at=payload["confirmed_at"],  # Different naming
                )
            )


# --8<-- [end:subscriber]

domain.init()
