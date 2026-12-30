from typing import Any

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="NewEventType")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


# --8<-- [start:event_types]
# Original event (keep for historical data)
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float


# New event for the updated business process
class OrderPlacedV2(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    line_items: list[Any]  # Renamed from 'items'
    subtotal: float  # Changed semantics
    tax: float  # New required field
    total: float
    currency: str  # New required field


# --8<-- [end:event_types]


# --8<-- [start:handler]
class Fulfillment(Aggregate):
    order_id: OrderId
    items: list[Any] = field(default_factory=list)
    total: float | None = None
    currency: str | None = None


class FulfillmentEventHandler(
    EventHandler,
    part_of=Fulfillment,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def on_order_placed_v1(self, event: OrderPlaced):
        """Handle historical events."""
        self._create_fulfillment(
            order_id=event.order_id,
            items=event.items,
            total=event.total,
            currency="USD",  # Assumed for v1 events
        )

    @handle(OrderPlacedV2)
    def on_order_placed_v2(self, event: OrderPlacedV2):
        """Handle current events."""
        self._create_fulfillment(
            order_id=event.order_id,
            items=event.line_items,
            total=event.total,
            currency=event.currency,
        )

    def _create_fulfillment(self, order_id, items, total, currency):
        # Shared implementation
        repo = current_domain.repository_for(Fulfillment)
        fulfillment = Fulfillment(
            order_id=order_id,
            items=items,
            total=total,
            currency=currency,
        )
        repo.add(fulfillment)


# --8<-- [end:handler]

domain.init()
