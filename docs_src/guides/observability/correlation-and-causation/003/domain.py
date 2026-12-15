from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Identifier, String

domain = Domain(name="Payments")


class Order(Aggregate):
    status: String(default="PENDING")


class ConfirmPayment(Command, part_of=Order):
    order_id: Identifier(required=True)


class ReserveInventory(Command, part_of=Order):
    order_id: Identifier(required=True)


class NotifyWarehouse(Command, part_of=Order):
    order_id: Identifier(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(ConfirmPayment)
    def confirm_payment(self, command: ConfirmPayment) -> None: ...

    @handle(ReserveInventory)
    def reserve_inventory(self, command: ReserveInventory) -> None: ...

    @handle(NotifyWarehouse)
    def notify_warehouse(self, command: NotifyWarehouse) -> None: ...


# --8<-- [start:payments]
class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, message):
        # The correlation_id from the source service is already in context.
        # Any commands dispatched here inherit it automatically.
        domain.process(
            ConfirmPayment(order_id=message["order_id"]),
        )


# --8<-- [end:payments]


# --8<-- [start:fulfillment]
class FulfillmentSubscriber(Subscriber, stream="fulfillment"):
    def __call__(self, message):
        # Both commands inherit the same correlation_id from the broker message.
        domain.process(ReserveInventory(order_id=message["order_id"]))
        domain.process(NotifyWarehouse(order_id=message["order_id"]))


# --8<-- [end:fulfillment]

domain.init()
