# --8<-- [start:full]
from protean import (
    Aggregate,
    Command,
    Domain,
    Event,
    ProcessManager,
    current_domain,
    handle,
)

domain = Domain(__file__, "ecommerce")


class RequestPayment(Command, part_of="Payment"):
    order_id: str
    amount: float


class CancelOrder(Command, part_of="Order"):
    order_id: str


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: float


class PaymentFailed(Event, part_of="Payment"):
    payment_id: str
    order_id: str
    reason: str


class Order(Aggregate):
    customer_id: str
    total: float


class Payment(Aggregate):
    order_id: str
    amount: float


class OrderPaymentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    order_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"
        current_domain.process(  # (1)
            RequestPayment(order_id=event.order_id, amount=event.total)
        )

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"
        current_domain.process(  # (2)
            CancelOrder(order_id=event.order_id)
        )


# --8<-- [end:full]

domain.init()
