import datetime

from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="MyApp")
domain.config["server"]["default_subscription_type"] = "stream"
domain.config["brokers"]["fulfillment_broker"] = {"provider": "inline"}
domain.config["brokers"]["analytics_broker"] = {"provider": "inline"}
domain.config["outbox"]["external_brokers"] = ["fulfillment_broker", "analytics_broker"]


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    status: str = "PLACED"

    def ship(self, tracking_number: str):
        self.status = "SHIPPED"
        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                shipped_at=datetime.datetime.now(datetime.UTC),
                tracking_number=tracking_number,
            )
        )

    def add_note(self, note: str):
        self.raise_(OrderNoteAdded(order_id=self.order_id, note=note))


# --8<-- [start:events]
class OrderShipped(Event, part_of=Order, published=True):
    order_id: OrderId
    shipped_at: datetime.datetime
    tracking_number: str | None = field(max_length=50, default=None)


class OrderNoteAdded(Event, part_of=Order):
    """Internal-only event — not published."""

    order_id: OrderId
    note: str | None = None


# --8<-- [end:events]

domain.init()
