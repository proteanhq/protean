from protean import Aggregate, Command, Domain, Event, ProcessManager
from protean.fields import auto

domain = Domain(name="ecommerce")

# --8<-- [start:aggregates]


type OrderId = str


# Cut down to one field each. Their own state and rules are not part of
# this pattern.
class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None


type PaymentId = str


class Payment(Aggregate):
    payment_id: PaymentId = auto(identifier=True)
    order_id: OrderId | None = None


class Inventory(Aggregate):
    order_id: OrderId | None = None


class Shipping(Aggregate):
    order_id: OrderId | None = None


# --8<-- [end:aggregates]

# --8<-- [start:messages]

# --- Events the PM reacts to ---


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    total: float | None = None


class PaymentConfirmed(Event, part_of="Payment"):
    payment_id: PaymentId
    order_id: OrderId
    amount: float | None = None


class PaymentFailed(Event, part_of="Payment"):
    payment_id: PaymentId
    order_id: OrderId
    reason: str | None = None


class InventoryReserved(Event, part_of="Inventory"):
    order_id: OrderId
    product_id: str


class InventoryReservationFailed(Event, part_of="Inventory"):
    order_id: OrderId
    reason: str | None = None


class ShipmentCreated(Event, part_of="Shipping"):
    shipment_id: str
    order_id: OrderId


class ShipmentDelivered(Event, part_of="Shipping"):
    shipment_id: str
    order_id: OrderId


class ShipmentRejected(Event, part_of="Shipping"):
    shipment_id: str
    order_id: OrderId
    reason: str | None = None


# --- Timeout event (published by an external scheduled job) ---


class OrderFulfillmentTimedOut(Event, part_of="Order"):
    order_id: OrderId
    stalled_status: str | None = None


# --- Commands the PM issues ---


class ReserveInventory(Command, part_of="Inventory"):
    order_id: OrderId


class ReleaseInventory(Command, part_of="Inventory"):
    order_id: OrderId


class RequestPayment(Command, part_of="Payment"):
    order_id: OrderId
    amount: float | None = None


class RefundPayment(Command, part_of="Payment"):
    order_id: OrderId
    payment_id: PaymentId


class CreateShipment(Command, part_of="Shipping"):
    order_id: OrderId


class CancelShipment(Command, part_of="Shipping"):
    order_id: OrderId
    shipment_id: str


class CancelOrder(Command, part_of="Order"):
    order_id: OrderId
    reason: str | None = None


# --8<-- [end:messages]


# --8<-- [start:process_manager]
from protean import current_domain, handle


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "ecommerce::order",
        "ecommerce::payment",
        "ecommerce::inventory",
        "ecommerce::shipping",
    ],
):
    order_id: OrderId | None = None
    payment_id: PaymentId | None = None
    shipment_id: str | None = None
    status: str = "new"

    # -----------------------------------------------------------
    # Step 1: Order placed -- start the process
    # -----------------------------------------------------------
    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        if self.status != "new":
            return  # Idempotent: already started

        self.order_id = event.order_id
        self.status = "awaiting_inventory"
        current_domain.process(ReserveInventory(order_id=event.order_id))

    # -----------------------------------------------------------
    # Step 2a: Inventory reserved -- request payment
    # -----------------------------------------------------------
    @handle(InventoryReserved, correlate="order_id")
    def on_inventory_reserved(self, event: InventoryReserved) -> None:
        if self.status != "awaiting_inventory":
            return  # Idempotent or out-of-order

        self.status = "awaiting_payment"
        current_domain.process(
            RequestPayment(
                order_id=event.order_id,
                amount=0.0,  # Amount resolved by Payment aggregate
            )
        )

    # -----------------------------------------------------------
    # Step 2b: Inventory reservation failed -- cancel order
    # -----------------------------------------------------------
    @handle(InventoryReservationFailed, correlate="order_id")
    def on_inventory_failed(self, event: InventoryReservationFailed) -> None:
        if self.status not in ("awaiting_inventory", "new"):
            return

        self.status = "cancelled"
        current_domain.process(
            CancelOrder(
                order_id=event.order_id,
                reason=f"Inventory unavailable: {event.reason}",
            )
        )
        self.mark_as_complete()

    # -----------------------------------------------------------
    # Step 3a: Payment confirmed -- create shipment
    # -----------------------------------------------------------
    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        if self.status != "awaiting_payment":
            return  # Idempotent: already past payment step

        self.payment_id = event.payment_id
        self.status = "awaiting_shipment"
        current_domain.process(CreateShipment(order_id=event.order_id))

    # -----------------------------------------------------------
    # Step 3b: Payment failed -- release inventory, cancel order
    # -----------------------------------------------------------
    @handle(PaymentFailed, correlate="order_id")
    def on_payment_failed(self, event: PaymentFailed) -> None:
        if self.status != "awaiting_payment":
            return

        self.status = "cancelled"
        current_domain.process(ReleaseInventory(order_id=event.order_id))
        current_domain.process(
            CancelOrder(
                order_id=event.order_id,
                reason=f"Payment failed: {event.reason}",
            )
        )
        self.mark_as_complete()

    # -----------------------------------------------------------
    # Step 4a: Shipment created -- record shipment ID
    # -----------------------------------------------------------
    @handle(ShipmentCreated, correlate="order_id")
    def on_shipment_created(self, event: ShipmentCreated) -> None:
        if self.status != "awaiting_shipment":
            return

        self.shipment_id = event.shipment_id
        self.status = "awaiting_delivery"

    # -----------------------------------------------------------
    # Step 4b: Shipment rejected -- refund payment, release
    #          inventory, cancel order
    # -----------------------------------------------------------
    @handle(ShipmentRejected, correlate="order_id")
    def on_shipment_rejected(self, event: ShipmentRejected) -> None:
        if self.status not in ("awaiting_shipment", "awaiting_delivery"):
            return

        self.status = "cancelled"

        # Compensate: refund the payment
        if self.payment_id:
            current_domain.process(
                RefundPayment(
                    order_id=event.order_id,
                    payment_id=self.payment_id,
                )
            )
        # Compensate: release inventory
        current_domain.process(ReleaseInventory(order_id=event.order_id))
        # Compensate: cancel the order
        current_domain.process(
            CancelOrder(
                order_id=event.order_id,
                reason=f"Shipment rejected: {event.reason}",
            )
        )
        self.mark_as_complete()

    # -----------------------------------------------------------
    # Step 5: Shipment delivered -- process complete
    # -----------------------------------------------------------
    @handle(ShipmentDelivered, correlate="order_id")
    def on_shipment_delivered(self, event: ShipmentDelivered) -> None:
        if self.status != "awaiting_delivery":
            return

        self.status = "completed"
        self.mark_as_complete()

    # -----------------------------------------------------------
    # Timeout: external timer detected a stalled process
    # -----------------------------------------------------------
    @handle(OrderFulfillmentTimedOut, correlate="order_id")
    def on_timeout(self, event: OrderFulfillmentTimedOut) -> None:
        if self.status in ("completed", "cancelled"):
            return  # Already terminal

        # Compensate based on how far the process progressed
        if self.shipment_id:
            current_domain.process(
                CancelShipment(order_id=event.order_id, shipment_id=self.shipment_id)
            )
        if self.payment_id:
            current_domain.process(
                RefundPayment(order_id=event.order_id, payment_id=self.payment_id)
            )
        if self.status != "new":
            current_domain.process(ReleaseInventory(order_id=event.order_id))

        self.status = "cancelled"
        self.mark_as_complete()
        current_domain.process(
            CancelOrder(
                order_id=event.order_id,
                reason=f"Timed out in '{event.stalled_status}' status",
            )
        )


# --8<-- [end:process_manager]

domain.init()
