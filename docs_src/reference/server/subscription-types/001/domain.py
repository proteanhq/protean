from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    current_domain,
)
from protean.fields import auto

domain = Domain(name="Shop")

# --8<-- [start:outbox]
domain.config["outbox"]["enabled"] = True
# --8<-- [end:outbox]


# --8<-- [start:model]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    total: float


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    total: float


# --8<-- [end:model]


# --8<-- [start:retries]
class RetryingHandler(
    EventHandler,
    part_of=Order,
    subscription_type="stream",
    subscription_config={
        "max_retries": 3,
        "retry_delay_seconds": 1,
    },
): ...


# --8<-- [end:retries]


# --8<-- [start:origin_filter]
class OriginFilteredHandler(
    EventHandler, part_of=Order, source_stream="manage_order"
): ...


# --8<-- [end:origin_filter]


# --8<-- [start:stream_config]
class StreamHandler(
    EventHandler,
    part_of=Order,
    subscription_type="stream",
    subscription_config={
        "messages_per_tick": 100,
        "blocking_timeout_ms": 5000,
        "max_retries": 3,
        "retry_delay_seconds": 1,
        "enable_dlq": True,
    },
): ...


# --8<-- [end:stream_config]


# --8<-- [start:stream_profile]
class ProductionHandler(
    EventHandler, part_of=Order, subscription_profile="production"
): ...


# --8<-- [end:stream_profile]


# --8<-- [start:event_store_config]
class EventStoreHandler(
    EventHandler,
    part_of=Order,
    subscription_type="event_store",
    subscription_config={
        "messages_per_tick": 100,
        "tick_interval": 1,
        "position_update_interval": 10,
    },
): ...


# --8<-- [end:event_store_config]


# --8<-- [start:projection_profile]
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    total: float | None = None


class OrderProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_profile="projection",
): ...


# --8<-- [end:projection_profile]


def place_order(total: float) -> Order:
    order = Order(total=total)
    order.raise_(OrderPlaced(order_id=order.order_id, total=total))
    current_domain.repository_for(Order).add(order)
    return order


domain.init()
