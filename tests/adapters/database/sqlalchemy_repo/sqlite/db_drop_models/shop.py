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
from protean.fields import HasMany, Identifier, String

domain = Domain(name="Shop")
domain.config["server"]["default_subscription_type"] = "stream"


class Order(Aggregate):
    lines = HasMany("OrderLine")


class OrderLine(Entity, part_of=Order):
    sku: String(max_length=20)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier()


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)


class OrderSummaryProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order], idempotent=True
):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        pass


class Customer(Aggregate):
    name: String(max_length=50)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass
