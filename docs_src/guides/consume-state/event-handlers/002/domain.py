from typing import Any

from protean import Aggregate, Domain, Event, EventHandler, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Orders")
domain.config["event_processing"] = "sync"

# --8<-- [start:outbox]
domain.config["outbox"]["enabled"] = True
# --8<-- [end:outbox]


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    quantity: int


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    quantity: int

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id, quantity=self.quantity))

    def ship(self):
        self.raise_(OrderShipped(order_id=self.order_id))


# --8<-- [start:audit]
class AuditEntry(Aggregate):
    event_type: str
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)

    @classmethod
    def from_event(cls, event):
        return cls(event_type=event.__class__.__name__, payload=event.payload)


class OrderAudit(EventHandler, part_of=Order):
    @handle("$any")
    def record(self, event):
        current_domain.repository_for(AuditEntry).add(AuditEntry.from_event(event))


# --8<-- [end:audit]


# --8<-- [start:source-stream]
class EmailNotifications(EventHandler, part_of=Order, source_stream="manage_order"):
    @handle(OrderShipped)
    def send_shipping_email(self, event: OrderShipped):
        # Only invoked when OrderShipped was triggered by a command
        # in the manage_order stream, not by a bulk import or replay.
        ...


# --8<-- [end:source-stream]


# --8<-- [start:subscription-config]
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile="production",
    subscription_config={
        "messages_per_tick": 100,
        "enable_dlq": True,
    },
):
    @handle(OrderPlaced)
    def send_confirmation(self, event): ...


# --8<-- [end:subscription-config]


# --8<-- [start:dlq]
class CriticalOrderHandler(
    EventHandler,
    part_of=Order,
    subscription_type="stream",
    subscription_config={
        "max_retries": 5,
        "enable_dlq": True,
    },
):
    @handle(OrderPlaced)
    def process_order(self, event: OrderPlaced):
        # If this fails 5 times, the message moves to the DLQ
        ...


# --8<-- [end:dlq]


# --8<-- [start:transient-retries]
class InventorySync(EventHandler, part_of=Order, retries=3, backoff="exponential"):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # A ConnectionError here is retried up to 3 times with exponential
        # backoff before the failure surfaces to the subscription.
        ...


# --8<-- [end:transient-retries]

domain.init()
