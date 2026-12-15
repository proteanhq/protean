from datetime import UTC, datetime

from protean import Aggregate, Domain, Event
from protean.fields import Auto, DateTime, Identifier, String, Text

domain = Domain(name="MyApp")
domain.config["server"]["default_subscription_type"] = "stream"
domain.config["brokers"]["fulfillment_broker"] = {"provider": "inline"}
domain.config["brokers"]["analytics_broker"] = {"provider": "inline"}
domain.config["outbox"]["external_brokers"] = ["fulfillment_broker", "analytics_broker"]


class Order(Aggregate):
    order_id: Auto(identifier=True)
    status: String(default="PLACED")

    def ship(self, tracking_number: str):
        self.status = "SHIPPED"
        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                shipped_at=datetime.now(UTC),
                tracking_number=tracking_number,
            )
        )

    def add_note(self, note: str):
        self.raise_(OrderNoteAdded(order_id=self.order_id, note=note))


# --8<-- [start:events]
class OrderShipped(Event, part_of=Order, published=True):
    order_id: Identifier(required=True)
    shipped_at: DateTime(required=True)
    tracking_number: String(max_length=50)


class OrderNoteAdded(Event, part_of=Order):
    """Internal-only event — not published."""

    order_id: Identifier(required=True)
    note: Text()


# --8<-- [end:events]

domain.init()
