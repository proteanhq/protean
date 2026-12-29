from protean import Aggregate, Command, Event, ProcessManager
from protean.utils.mixins import handle


class Order(Aggregate):
    customer_id: str | None = None
    total: float | None = None
    status: str = "new"

    @classmethod
    def place(cls, customer_id: str, total: float):
        order = cls(customer_id=customer_id, total=total)
        order.raise_(
            OrderPlaced(order_id=order.id, customer_id=customer_id, total=total)
        )
        return order


class Payment(Aggregate):
    order_id: str | None = None
    amount: float | None = None
    status: str = "pending"

    @classmethod
    def confirm(cls, order_id: str, amount: float):
        payment = cls(order_id=order_id, amount=amount, status="confirmed")
        payment.raise_(
            PaymentConfirmed(payment_id=payment.id, order_id=order_id, amount=amount)
        )
        return payment

    @classmethod
    def fail(cls, order_id: str, reason: str):
        payment = cls(order_id=order_id, amount=0.0, status="failed")
        payment.raise_(
            PaymentFailed(payment_id=payment.id, order_id=order_id, reason=reason)
        )
        return payment


class Shipping(Aggregate):
    order_id: str | None = None
    status: str = "pending"

    @classmethod
    def deliver(cls, order_id: str):
        shipping = cls(order_id=order_id, status="delivered")
        shipping.raise_(ShipmentDelivered(order_id=order_id))
        return shipping


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None
    customer_id: str | None = None
    total: float | None = None


class PaymentConfirmed(Event, part_of=Payment):
    payment_id: str | None = None
    order_id: str | None = None
    amount: float | None = None


class PaymentFailed(Event, part_of=Payment):
    payment_id: str | None = None
    order_id: str | None = None
    reason: str | None = None


class ShipmentDelivered(Event, part_of=Shipping):
    order_id: str | None = None


class RequestPayment(Command):
    order_id: str | None = None
    amount: float | None = None


class CancelOrder(Command):
    order_id: str | None = None


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["test::order", "test::payment", "test::shipping"],
):
    order_id: str | None = None
    payment_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.payment_id = event.payment_id
        self.status = "awaiting_shipment"

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"

    @handle(ShipmentDelivered, correlate="order_id")
    def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
        self.status = "completed"
        self.mark_as_complete()
