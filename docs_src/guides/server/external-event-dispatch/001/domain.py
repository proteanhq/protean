import datetime

from protean import Aggregate, Domain, Event, current_domain
from protean.fields import auto, field

domain = Domain(
    name="MyApp",
    config={
        "server": {"default_subscription_type": "stream"},
        "brokers": {
            "default": {"provider": "inline"},
            "partner_events": {"provider": "inline"},
        },
        "outbox": {
            "enabled": True,
            "broker": "default",
            "external_brokers": ["partner_events"],
        },
    },
)


# --8<-- [start:aggregate]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    status: str = field(max_length=20, default="PLACED")

    def ship(self, tracking_number: str) -> None:
        self.status = "SHIPPED"
        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                shipped_at=datetime.datetime.now(datetime.UTC),
                tracking_number=tracking_number,
            )
        )


# --8<-- [end:aggregate]


# --8<-- [start:event]
class OrderShipped(Event, part_of=Order, published=True):
    order_id: OrderId
    shipped_at: datetime.datetime
    tracking_number: str | None = field(max_length=50, default=None)


# --8<-- [end:event]


# --8<-- [start:internal_event]
class OrderPacked(Event, part_of=Order):
    order_id: OrderId


# --8<-- [end:internal_event]


def ship_order(tracking_number: str) -> Order:
    order = Order()
    order.ship(tracking_number)
    current_domain.repository_for(Order).add(order)
    return order


def pack_order() -> Order:
    order = Order()
    order.raise_(OrderPacked(order_id=order.order_id))
    current_domain.repository_for(Order).add(order)
    return order


domain.init()
