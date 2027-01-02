from protean import Aggregate, Domain, Event, EventHandler, current_domain, handle
from protean.fields import auto

domain = Domain(
    name="Shop",
    config={
        "outbox": {"enabled": True},
        "server": {"default_subscription_type": "stream"},
    },
)


# --8<-- [start:model]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    total: float


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    total: float


# --8<-- [end:model]


# --8<-- [start:handler]
class OrderHandler(EventHandler, part_of=Order, sequential_by="order_id"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None: ...


# --8<-- [end:handler]


def place_order(total: float) -> Order:
    order = Order(total=total)
    order.raise_(OrderPlaced(order_id=order.order_id, total=total))
    current_domain.repository_for(Order).add(order)
    return order


domain.init()
