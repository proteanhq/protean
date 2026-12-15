from protean import Aggregate, Domain, Event, EventHandler, Projection, handle
from protean.fields import Float, Identifier, String

domain = Domain(name="Shop")


# --8<-- [start:model]
class Order(Aggregate):
    total: Float()


class OrderCreated(Event, part_of=Order):
    order_id: Identifier(required=True)


class OrderShipped(Event, part_of=Order):
    order_id: Identifier(required=True)


class Notification(Aggregate):
    message: String()


class Inventory(Aggregate):
    sku: String()


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)
    total: Float()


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
