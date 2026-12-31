from typing import Any

from protean import Aggregate, Domain, Event, Upcaster, apply
from protean.fields import auto, field

domain = Domain(name="ReplayWithUpcasting")


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: OrderId
    customer_id: str
    line_items: list[Any]
    subtotal: float
    tax: float
    total: float
    currency: str


class UpcastOrderPlacedV1ToV2(
    Upcaster,
    event_type=OrderPlaced,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastOrderPlacedV2ToV3(
    Upcaster,
    event_type=OrderPlaced,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["line_items"] = data.pop("items", [])
        data["subtotal"] = data["total"]
        data["tax"] = 0.0
        return data


# --8<-- [start:aggregate]
class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None
    items: list[Any] = field(default_factory=list)
    total: float | None = None
    currency: str | None = None

    @apply
    def on_order_placed(self, event: OrderPlaced):
        """Always receives current schema — upcasters handle old versions."""
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.line_items
        self.total = event.total
        self.currency = event.currency


# --8<-- [end:aggregate]

domain.init()
