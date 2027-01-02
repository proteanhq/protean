from protean import Aggregate, Domain, Event, EventHandler, Projection, handle
from protean.fields import auto

domain = Domain(name="Shop")

# --8<-- [start:outbox]
domain.config["outbox"]["enabled"] = True
# --8<-- [end:outbox]


# --8<-- [start:model]
class Order(Aggregate):
    total: float | None = None


class OrderCreated(Event, part_of=Order):
    order_id: str


class OrderShipped(Event, part_of=Order):
    order_id: str


class Notification(Aggregate):
    message: str | None = None


class Inventory(Aggregate):
    sku: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    total: float | None = None


# --8<-- [end:model]


# --8<-- [start:decorator]
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_type="stream",
    subscription_profile="production",
    subscription_config={
        "messages_per_tick": 50,
        "enable_dlq": True,
    },
):
    @handle(OrderCreated)
    def handle_order_created(self, event): ...


# --8<-- [end:decorator]

domain.init()
