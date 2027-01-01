from typing import Any

from protean import Aggregate, Domain, Event, apply
from protean.fields import auto, field

# --8<-- [start:events]
domain = Domain(name="ReplayWithoutUpcasting")


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float


class OrderPlacedV2(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    line_items: list[Any]
    subtotal: float
    tax: float
    total: float
    currency: str


# --8<-- [end:events]


# --8<-- [start:aggregate]
class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None
    items: list[Any] = field(default_factory=list)
    total: float | None = None
    currency: str | None = None

    @apply
    def on_order_placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.items
        self.total = event.total
        self.currency = getattr(event, "currency", "USD")

    @apply
    def on_order_placed_v2(self, event: OrderPlacedV2):
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.line_items
        self.total = event.total
        self.currency = event.currency


# --8<-- [end:aggregate]

domain.init()
