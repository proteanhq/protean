"""The shop the decorator form declares, for the parity tests."""

from protean import (
    Domain,
    Index,
    handle,
)
from protean.fields import auto, field


def build_with_decorators():
    domain = Domain(name="Shop")

    @domain.aggregate(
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
    )
    class Order:
        name: str | None = field(max_length=50, default=None)
        items: list["LineItem"] = field(default_factory=list)
        address: "Address | None" = None

    @domain.entity(
        auto_add_id_field=True,
        indexes=(Index("sku"),),
        part_of=Order,
        limit=20,
        suppress_checks=("AGGREGATE_WITHOUT_COMMAND_HANDLER",),
        deprecated="0.18",
    )
    class LineItem:
        sku: str | None = field(max_length=20, default=None)

    @domain.value_object(part_of=Order, suppress_checks=(), deprecated="0.18")
    class Address:
        city: str | None = None

    @domain.command(part_of=Order, version=1, superseded_by="PlaceOrder")
    class PlaceOrderV1:
        name: str | None = None

    @domain.command(
        part_of=Order,
        suppress_checks=(),
        version=2,
        superseded_by=None,
        lenient=True,
        deprecated="0.18",
    )
    class PlaceOrder:
        name: str | None = None

    @domain.event(part_of=Order, version=1, superseded_by="OrderPlaced")
    class OrderPlacedV1:
        order_id: str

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
        order_id: str

    @domain.projection(
        cache=None,
        externally_populated=False,
        indexes=(Index("name"),),
        order_by=("name",),
        database="default",
        limit=10,
        suppress_checks=(),
        deprecated="0.18",
    )
    class OrderSummary:
        order_id: str = auto(identifier=True)
        name: str | None = field(max_length=255, default=None)

    @domain.query(part_of=OrderSummary, suppress_checks=(), deprecated="0.18")
    class GetOrder:
        order_id: str | None = None

    @domain.process_manager(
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
        order_id: str | None = None
        state: str | None = None

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event): ...

    domain.init(traverse=False)
    return domain, locals()
