"""The shop the class form declares, for the parity tests."""

from protean import (
    Aggregate,
    Command,
    Domain,
    Entity,
    Event,
    Index,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    handle,
)
from protean.fields import HasMany, Identifier, String
from protean.fields import ValueObject as VOField


def build_with_class_statements():
    domain = Domain(name="Shop")

    class Order(
        Aggregate,
        domain=domain,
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
    ):
        name = String(max_length=50)
        items = HasMany("LineItem")
        address = VOField("Address")

    class LineItem(
        Entity,
        domain=domain,
        auto_add_id_field=True,
        indexes=(Index("sku"),),
        part_of=Order,
        database="default",
        schema_name="line_items",
        limit=20,
        suppress_checks=("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        deprecated="0.18",
    ):
        sku = String(max_length=20)

    class Address(
        ValueObject, domain=domain, part_of=Order, suppress_checks=(), deprecated="0.18"
    ):
        city = String()

    class PlaceOrderV1(
        Command, domain=domain, part_of=Order, version=1, superseded_by="PlaceOrder"
    ):
        name = String()

    class PlaceOrder(
        Command,
        domain=domain,
        part_of=Order,
        suppress_checks=(),
        version=2,
        superseded_by=None,
        lenient=True,
        deprecated="0.18",
    ):
        name = String()

    class OrderPlacedV1(
        Event, domain=domain, part_of=Order, version=1, superseded_by="OrderPlaced"
    ):
        order_id = Identifier(required=True)

    class OrderPlaced(
        Event,
        domain=domain,
        part_of=Order,
        published=True,
        suppress_checks=(),
        version=2,
        superseded_by=None,
        lenient=False,
        deprecated="0.18",
    ):
        order_id = Identifier(required=True)

    class OrderSummary(
        Projection,
        domain=domain,
        cache=None,
        externally_populated=False,
        indexes=(Index("name"),),
        order_by=("name",),
        database="default",
        schema_name="order_summaries",
        limit=10,
        suppress_checks=(),
        deprecated="0.18",
    ):
        order_id = Identifier(identifier=True)
        name = String()

    class GetOrder(
        Query,
        domain=domain,
        part_of=OrderSummary,
        suppress_checks=(),
        deprecated="0.18",
    ):
        order_id = Identifier()

    class Fulfilment(
        ProcessManager,
        domain=domain,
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
    ):
        order_id = Identifier()
        state = String()

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event): ...

    domain.init(traverse=False)
    return domain, locals()
