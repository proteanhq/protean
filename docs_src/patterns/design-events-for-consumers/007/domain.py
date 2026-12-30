import datetime
from typing import Any

from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="ProjectionDrivenEvents")
domain.config["event_processing"] = "sync"


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str
    status: str = "draft"


# --8<-- [start:projection]
class OrderSummaryProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
    item_count: int | None = None
    total: float | None = None
    placed_at: datetime.datetime | None = None
    shipped_at: datetime.datetime | None = None


# --8<-- [end:projection]


# --8<-- [start:events]
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
    shipped_at: datetime.datetime


# --8<-- [end:events]


# --8<-- [start:projector]
class OrderSummaryProjector(
    Projector,
    projector_for=OrderSummaryProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # No aggregate loading needed -- event has everything
        projection = OrderSummaryProjection(
            order_id=event.order_id,
            customer_name=event.customer_name,
            status="placed",
            item_count=len(event.items),
            total=event.total,
            placed_at=event.placed_at,
        )
        current_domain.repository_for(OrderSummaryProjection).add(projection)

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderSummaryProjection)
        projection = repo.get(event.order_id)
        projection.status = "shipped"
        projection.shipped_at = event.shipped_at
        repo.add(projection)


# --8<-- [end:projector]

domain.init()
