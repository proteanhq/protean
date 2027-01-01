from protean import (
    Aggregate,
    Command,
    Domain,
    Event,
    ProcessManager,
    current_domain,
    handle,
)

domain = Domain(name="ecommerce")


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: float


class Order(Aggregate):
    customer_id: str
    total: float


# --8<-- [start:external_events]


# Define external event classes in YOUR domain (no imports from other packages)
class PaymentReceived(Event):
    payment_id: str
    order_id: str
    amount: float | None = None


class InventoryReserved(Event):
    order_id: str
    product_id: str


class InventoryUnavailable(Event):
    order_id: str
    product_id: str


# Register them with the type strings used by the publishing domains
domain.register_external_event(PaymentReceived, "Billing.PaymentReceived.v1")
domain.register_external_event(InventoryReserved, "Inventory.InventoryReserved.v1")
domain.register_external_event(
    InventoryUnavailable, "Inventory.InventoryUnavailable.v1"
)
# --8<-- [end:external_events]


# --8<-- [start:process_manager]
class ReserveInventory(Command, part_of="Order"):
    order_id: str


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "ecommerce::order",  # Own domain
        "billing::payment",  # External domain
        "inventory::inventory_item",  # External domain
    ],
):
    order_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentReceived, correlate="order_id")
    def on_payment_received(self, event: PaymentReceived) -> None:
        if self.status != "awaiting_payment":
            return
        self.status = "awaiting_inventory"
        current_domain.process(ReserveInventory(order_id=event.order_id))

    @handle(InventoryReserved, correlate="order_id")
    def on_inventory_reserved(self, event: InventoryReserved) -> None:
        if self.status != "awaiting_inventory":
            return
        self.status = "completed"
        self.mark_as_complete()

    @handle(InventoryUnavailable, correlate="order_id", end=True)
    def on_inventory_unavailable(self, event: InventoryUnavailable) -> None:
        self.status = "inventory_unavailable"


# --8<-- [end:process_manager]

domain.init()
