"""Declare a shop with every public option of each domain kind."""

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
from protean.fields import auto, field


def build_with_class_statements():
    domain = Domain(name="Shop", config={"outbox": {"enabled": True}})

    class Order(
        Aggregate,
        domain=domain,
        auto_add_id_field=True,
        fact_events=True,
        indexes=(Index("name"),),
        database="default",
        stream_category="orders",
        limit=50,
        suppress_checks=("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        reserved=("legacy",),
        event_sourced=False,
        deprecated="0.18",
    ):
        name: str | None = field(max_length=50, default=None)
        items: list["LineItem"] = field(default_factory=list)
        address: "Address | None" = None

    class LineItem(
        Entity,
        domain=domain,
        auto_add_id_field=True,
        indexes=(Index("sku"),),
        part_of=Order,
        limit=20,
        suppress_checks=("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        deprecated="0.18",
    ):
        sku: str | None = field(max_length=20, default=None)

    class Address(
        ValueObject, domain=domain, part_of=Order, suppress_checks=(), deprecated="0.18"
    ):
        city: str | None = None

    class PlaceOrderV1(
        Command, domain=domain, part_of=Order, version=1, superseded_by="PlaceOrder"
    ):
        name: str | None = None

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
        name: str | None = None

    class OrderPlacedV1(
        Event, domain=domain, part_of=Order, version=1, superseded_by="OrderPlaced"
    ):
        order_id: str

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
        order_id: str

    class OrderSummary(
        Projection,
        domain=domain,
        cache=None,
        externally_populated=False,
        indexes=(Index("name"),),
        order_by=("name",),
        database="default",
        limit=10,
        suppress_checks=(),
        deprecated="0.18",
    ):
        order_id: str = auto(identifier=True)
        name: str | None = field(max_length=255, default=None)

    class GetOrder(
        Query,
        domain=domain,
        part_of=OrderSummary,
        suppress_checks=(),
        deprecated="0.18",
    ):
        order_id: str | None = None

    class Fulfilment(
        ProcessManager,
        domain=domain,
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
        order_id: str | None = None
        state: str | None = None

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event): ...

    domain.init(traverse=False)
    return domain, locals()
