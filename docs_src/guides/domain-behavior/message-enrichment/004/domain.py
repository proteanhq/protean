# --8<-- [start:setup]
import datetime
from typing import Any

from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain, g

domain = Domain(name="SaasApp")


@domain.event_enricher
def enrich_event_with_tenant(event, aggregate):
    return {"tenant_id": getattr(g, "tenant_id", None)}


@domain.event_enricher
def enrich_event_with_audit(event, aggregate):
    return {
        "user_id": getattr(g, "user_id", None),
        "request_id": getattr(g, "request_id", None),
    }


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[dict[str, Any]] = field(default_factory=list)

    def place(self) -> None:
        self.raise_(OrderPlaced(order_id=self.order_id, items=self.items))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    items: list[dict[str, Any]]


# --8<-- [end:setup]


# --8<-- [start:handler]
class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    reservations: list[dict[str, Any]] = field(default_factory=list)

    def reserve(self, order_id: str, quantity: int, tenant_id: str) -> None:
        self.reservations = [
            *self.reservations,
            {"order_id": order_id, "quantity": quantity, "tenant_id": tenant_id},
        ]


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="saasapp::order",
):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # Access enriched metadata from the message in context
        tenant_id = g.message_in_context.metadata.extensions.get("tenant_id")

        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.get(item["product_id"])
            inventory.reserve(
                order_id=event.order_id,
                quantity=item["quantity"],
                tenant_id=tenant_id,  # Pass to domain logic if needed
            )
            repo.add(inventory)


# --8<-- [end:handler]


# --8<-- [start:projector]
class OrderAuditProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    action: str
    performed_by: str | None = None
    request_id: str | None = None
    tenant_id: str | None = None
    timestamp: datetime.datetime | None = None


class OrderAuditProjector(
    Projector,
    projector_for=OrderAuditProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        extensions = g.message_in_context.metadata.extensions

        repo = current_domain.repository_for(OrderAuditProjection)
        repo.add(
            OrderAuditProjection(
                order_id=event.order_id,
                action="placed",
                performed_by=extensions.get("user_id") or "unknown",
                request_id=extensions.get("request_id"),
                tenant_id=extensions.get("tenant_id"),
                timestamp=g.message_in_context.metadata.headers.time,
            )
        )


# --8<-- [end:projector]

domain.init()
