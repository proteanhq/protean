# --8<-- [start:domain]
# my_app/fulfillment/__init__.py
from protean import Domain

fulfillment_domain = Domain(name="Fulfillment")
# --8<-- [end:domain]


# --8<-- [start:external-events]
from protean import Event
from protean.fields import auto


# Define the external event class in your domain.
# This is YOUR domain's representation of the external event.
# It does not import from the other domain's package.
class PaymentReceived(Event):
    payment_id: str
    order_id: str
    amount: float | None = None


class StockReserved(Event):
    order_id: str
    inventory_item_id: str
    quantity: float | None = None


class StockUnavailable(Event):
    order_id: str
    inventory_item_id: str


# Register external events with their type strings
fulfillment_domain.register_external_event(
    PaymentReceived, "Billing.PaymentReceived.v1"
)
fulfillment_domain.register_external_event(StockReserved, "Inventory.StockReserved.v1")
fulfillment_domain.register_external_event(
    StockUnavailable, "Inventory.StockUnavailable.v1"
)
# --8<-- [end:external-events]


# --8<-- [start:process-manager]
from protean import Aggregate, ProcessManager, handle


# The fulfillment domain's own order and event
class Order(Aggregate):
    status: str = "new"


class OrderPlaced(Event, part_of=Order):
    order_id: str


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "fulfillment::order",  # Own domain
        "billing::payment",  # External domain stream
        "inventory::inventory_item",  # External domain stream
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
        self.status = "awaiting_stock"

    @handle(StockReserved, correlate="order_id")
    def on_stock_reserved(self, event: StockReserved) -> None:
        if self.status != "awaiting_stock":
            return
        self.status = "completed"
        self.mark_as_complete()

    @handle(StockUnavailable, correlate="order_id", end=True)
    def on_stock_unavailable(self, event: StockUnavailable) -> None:
        self.status = "stock_unavailable"


# --8<-- [end:process-manager]


# --8<-- [start:event-handler]
from protean import EventHandler, current_domain


# Fulfillment's own copy of the identity event, and its shipment aggregate
class CustomerRegistered(Event):
    customer_id: str
    name: str


fulfillment_domain.register_external_event(
    CustomerRegistered, "Identity.CustomerRegistered.v1"
)


class Shipment(Aggregate):
    recipient_id: str


class CustomerSyncHandler(
    EventHandler,
    part_of=Shipment,
    stream_category="identity::customer",
):
    @handle(CustomerRegistered)
    def on_registered(self, event: CustomerRegistered):
        recipient = Recipient(
            customer_id=event.customer_id,
            name=event.name,
        )
        current_domain.repository_for(Recipient).add(recipient)


# --8<-- [end:event-handler]


# --8<-- [start:subscriber]
from protean import Command, CommandHandler, Subscriber


class CreateRecipient(Command, part_of="Recipient"):
    customer_id: str
    name: str
    address: str | None = None


class RecipientCommandHandler(CommandHandler, part_of="Recipient"):
    @handle(CreateRecipient)
    def create_recipient(self, command: CreateRecipient) -> None:
        current_domain.repository_for(Recipient).add(
            Recipient(
                customer_id=command.customer_id,
                name=command.name,
                delivery_address=command.address,
            )
        )


class CustomerEventSubscriber(Subscriber, stream="identity_customer_events"):
    """Anti-corruption layer: translates external customer events."""

    def __call__(self, payload: dict) -> None:
        event_type = payload.get("type")

        if event_type == "CustomerRegistered":
            current_domain.process(
                CreateRecipient(
                    customer_id=payload["customer_id"],
                    name=payload["full_name"],  # Field name translation
                    address=payload.get("shipping_address"),
                )
            )


# --8<-- [end:subscriber]


# --8<-- [start:correlation]


# Fulfillment context: local representation with only relevant fields
class Recipient(Aggregate):
    recipient_id: str = auto(identifier=True)
    customer_id: str  # Correlation ID
    name: str
    delivery_address: str | None = None


# --8<-- [end:correlation]
