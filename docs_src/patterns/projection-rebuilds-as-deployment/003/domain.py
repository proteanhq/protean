from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    Event,
    Projection,
    Projector,
    handle,
)
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=100)
    subtotal: float = 0.0
    tax: float = 0.0
    shipping: float = 0.0
    status: str = field(max_length=20, default="draft")

    def place(self) -> None:
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_name=self.customer_name,
                subtotal=self.subtotal,
                tax=self.tax,
                shipping=self.shipping,
            )
        )

    def ship(self) -> None:
        self.status = "shipped"
        self.raise_(OrderShipped(order_id=self.order_id))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None


class OrderShipped(Event, part_of=Order):
    order_id: OrderId


# --8<-- [start:blue_green]
# The existing projection -- still serving traffic
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total: float | None = None
    status: str | None = field(max_length=20, default=None)


# The new projection. Its database model names a new table for the same data.
class OrderSummaryV2(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None
    total: float | None = None
    status: str | None = field(max_length=20, default=None)


class OrderSummaryV2Model(
    DatabaseModel, part_of=OrderSummaryV2, schema_name="order_summary_v2"
):
    pass


# --8<-- [end:blue_green]


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummary)
        repo.add(
            OrderSummary(
                order_id=event.order_id,
                customer_name=event.customer_name,
                total=event.subtotal + event.tax + event.shipping,
                status="placed",
            )
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderSummary)
        summary = repo.get(event.order_id)
        summary.status = "shipped"
        repo.add(summary)


# --8<-- [start:v2_projector]
class OrderSummaryV2Projector(
    Projector,
    projector_for=OrderSummaryV2,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummaryV2)
        # A rebuild may already hold this row: the new projector's first Engine
        # run starts at the beginning of the event store and replays it
        try:
            repo.get(event.order_id)
            return
        except ObjectNotFoundError:
            pass
        repo.add(
            OrderSummaryV2(
                order_id=event.order_id,
                customer_name=event.customer_name,
                subtotal=event.subtotal,
                tax=event.tax,
                shipping=event.shipping,
                total=event.subtotal + event.tax + event.shipping,
                status="placed",
            )
        )

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderSummaryV2)
        summary = repo.get(event.order_id)
        summary.status = "shipped"
        repo.add(summary)


# --8<-- [end:v2_projector]


# --8<-- [start:rebuild_v2]
def rebuild_v2():
    with domain.domain_context():
        result = domain.rebuild_projection(OrderSummaryV2)

        if result.success:
            print(
                f"OrderSummaryV2 rebuilt: {result.events_dispatched} events processed"
            )
        else:
            print(f"Rebuild failed: {result.errors}")
    return result


# --8<-- [end:rebuild_v2]


# --8<-- [start:api_before]
from fastapi import FastAPI

app = FastAPI()


# Before: reading from the old projection
@app.get("/orders/{order_id}/summary")
def get_order_summary(order_id: str):
    return domain.view_for(OrderSummary).get(order_id).to_dict()


# --8<-- [end:api_before]


# --8<-- [start:api_after]
app = FastAPI()


# After: reading from the new projection
@app.get("/orders/{order_id}/summary")
def get_order_summary_v2(order_id: str):
    return domain.view_for(OrderSummaryV2).get(order_id).to_dict()


# --8<-- [end:api_after]


# --8<-- [start:monitor]
from protean.utils.projection_rebuilder import RebuildResult


def rebuild_and_report() -> RebuildResult:
    with domain.domain_context():
        result: RebuildResult = domain.rebuild_projection(OrderSummaryV2)

        # Basic outcome
        print(f"Projection:   {result.projection_name}")
        print(f"Success:      {result.success}")

        # Volume stats
        print(f"Dispatched:   {result.events_dispatched}")
        print(f"Skipped:      {result.events_skipped}")

        # Infrastructure stats
        print(f"Projectors:   {result.projectors_processed}")
        print(f"Categories:   {result.categories_processed}")

        # Errors (empty list on success)
        if result.errors:
            for error in result.errors:
                print(f"  ERROR: {error}")
    return result


# --8<-- [end:monitor]

domain.init()
