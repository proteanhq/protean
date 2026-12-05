"""The shop the decorator form declares, for the parity tests."""

from protean import (
    Domain,
    Index,
    handle,
)
from protean.fields import HasMany, Identifier, String
from protean.fields import ValueObject as VOField


def build_with_decorators():
    domain = Domain(name="Shop")

    @domain.aggregate(
        auto_add_id_field=True,
        fact_events=True,
        indexes=(Index("name"),),
        database="default",
        schema_name="orders",
        stream_category="orders",
        limit=50,
        suppress_checks=("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        reserved=("legacy",),
        event_sourced=False,
        deprecated="0.18",
    )
    class Order:
        name = String(max_length=50)
        items = HasMany("LineItem")
        address = VOField("Address")

    @domain.entity(
        auto_add_id_field=True,
        indexes=(Index("sku"),),
        part_of=Order,
        database="default",
        schema_name="line_items",
        limit=20,
        suppress_checks=("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        deprecated="0.18",
    )
    class LineItem:
        sku = String(max_length=20)

    @domain.value_object(part_of=Order, suppress_checks=(), deprecated="0.18")
    class Address:
        city = String()

    @domain.command(part_of=Order, version=1, superseded_by="PlaceOrder")
    class PlaceOrderV1:
        name = String()

    @domain.command(
        part_of=Order,
        suppress_checks=(),
        version=2,
        superseded_by=None,
        lenient=True,
        deprecated="0.18",
    )
    class PlaceOrder:
        name = String()

    @domain.event(part_of=Order, version=1, superseded_by="OrderPlaced")
    class OrderPlacedV1:
        order_id = Identifier(required=True)

    @domain.event(
        part_of=Order,
        published=True,
        suppress_checks=(),
        version=2,
        superseded_by=None,
        lenient=False,
        deprecated="0.18",
    )
    class OrderPlaced:
        order_id = Identifier(required=True)

    @domain.projection(
        cache=None,
        externally_populated=False,
        indexes=(Index("name"),),
        order_by=("name",),
        database="default",
        schema_name="order_summaries",
        limit=10,
        suppress_checks=(),
        deprecated="0.18",
    )
    class OrderSummary:
        order_id = Identifier(identifier=True)
        name = String()

    @domain.query(part_of=OrderSummary, suppress_checks=(), deprecated="0.18")
    class GetOrder:
        order_id = Identifier()

    @domain.process_manager(
        auto_add_id_field=True,
        stream_category="fulfilment",
        stream_categories=["orders"],
        aggregates=[Order],
        sequential_by=True,
        subscription_type="STREAM",
        subscription_profile="PRODUCTION",
        subscription_config={"batch_size": 5},
        suppress_checks=(),
        deprecated="0.18",
    )
    class Fulfilment:
        order_id = Identifier()
        state = String()

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event): ...

    domain.init(traverse=False)
    return domain, locals()
