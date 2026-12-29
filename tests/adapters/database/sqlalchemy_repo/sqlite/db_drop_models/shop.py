"""One element of each kind that has a table, with the outbox and the processed-message marker."""

from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    Entity,
    Event,
    Projection,
    Projector,
)
from protean.core.projector import on
from protean.fields import auto, field

domain = Domain(name="Shop")
domain.config["server"]["default_subscription_type"] = "stream"


class Order(Aggregate):
    lines: list["OrderLine"] = field(default_factory=list)


class OrderLine(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)


class OrderSummaryProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order], idempotent=True
):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        pass


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass
