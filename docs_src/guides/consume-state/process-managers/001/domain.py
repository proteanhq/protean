# --8<-- [start:full]
from protean import Aggregate, Domain, Event, ProcessManager, handle

domain = Domain(__file__, "ecommerce")


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: float


class PaymentConfirmed(Event, part_of="Payment"):
    payment_id: str
    order_id: str
    amount: float


class PaymentFailed(Event, part_of="Payment"):
    payment_id: str
    order_id: str
    reason: str


class ShipmentDelivered(Event, part_of="Shipping"):
    order_id: str


class Order(Aggregate):
    customer_id: str
    total: float
    status: str = "new"


class Payment(Aggregate):
    order_id: str
    amount: float


class Shipping(Aggregate):
    order_id: str


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment", "ecommerce::shipping"],
):
    order_id: str | None = None
    payment_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")  # (1) (2)
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.payment_id = event.payment_id
        self.status = "awaiting_shipment"

    @handle(PaymentFailed, correlate="order_id", end=True)  # (3)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "cancelled"

    @handle(ShipmentDelivered, correlate="order_id")
    def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
        self.status = "completed"
        self.mark_as_complete()  # (4)


# --8<-- [end:full]

domain.init()
