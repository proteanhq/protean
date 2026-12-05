"""The plain kinds the decorator form declares, for the parity tests."""

from protean import Domain, handle, read
from protean.core.event_sourced_repository import BaseEventSourcedRepository
from protean.fields import Identifier, String


def build_with_decorators():
    domain = Domain(name="Shop")

    @domain.aggregate(stream_category="orders")
    class Order:
        name = String()

    @domain.aggregate(event_sourced=True, stream_category="carts")
    class Cart:
        name = String()

    @domain.command(part_of=Order)
    class PlaceOrder:
        name = String()

    @domain.event(part_of=Order, version=2)
    class OrderPlaced:
        order_id = Identifier(required=True)

    @domain.projection
    class OrderSummary:
        order_id = Identifier(identifier=True)
        name = String()

    @domain.query(part_of=OrderSummary)
    class GetOrder:
        order_id = Identifier()

    @domain.application_service(part_of=Order, suppress_checks=(), deprecated="0.18")
    class OrderService:
        pass

    @domain.domain_service(part_of=[Order, Cart], suppress_checks=(), deprecated="0.18")
    class Pricing:
        pass

    @domain.command_handler(
        part_of=Order,
        timeout=5.0,
        retries=2,
        backoff="fixed",
        retry_exceptions=[ValueError],
        sequential_by="name",
        subscription_type="STREAM",
        subscription_profile="PRODUCTION",
        subscription_config={"batch_size": 5},
        suppress_checks=(),
        deprecated="0.18",
    )
    class OrderCommands:
        @handle(PlaceOrder)
        def place(self, command): ...

    @domain.event_handler(
        part_of=Order,
        source_stream="orders",
        stream_category="orders",
        retries=2,
        backoff="fixed",
        retry_exceptions=[ValueError],
        sequential_by="order_id",
        subscription_type="STREAM",
        subscription_profile="PRODUCTION",
        subscription_config={"batch_size": 5},
        suppress_checks=(),
        deprecated="0.18",
    )
    class OrderEvents:
        @handle(OrderPlaced)
        def placed(self, event): ...

    @domain.projector(
        projector_for=OrderSummary,
        aggregates=[Order],
        stream_categories=["orders"],
        retries=2,
        backoff="fixed",
        retry_exceptions=[ValueError],
        sequential_by="order_id",
        subscription_type="STREAM",
        subscription_profile="PRODUCTION",
        subscription_config={"batch_size": 5},
        idempotent=True,
        suppress_checks=(),
        deprecated="0.18",
    )
    class OrderSummaryProjector:
        @handle(OrderPlaced)
        def placed(self, event): ...

    @domain.query_handler(part_of=OrderSummary, suppress_checks=(), deprecated="0.18")
    class OrderQueries:
        @read(GetOrder)
        def get(self, query): ...

    @domain.repository(
        part_of=Order, database_type="memory", suppress_checks=(), deprecated="0.18"
    )
    class OrderRepository:
        pass

    @domain.database_model(
        part_of=Order,
        database_type="memory",
        schema_name="orders",
        suppress_checks=(),
        deprecated="0.18",
    )
    class OrderModel:
        pass

    @domain.subscriber(
        broker="default",
        stream="payments",
        suppress_checks=(),
        idempotent=True,
        database="default",
        deprecated="0.18",
    )
    class Payments:
        def __call__(self, payload): ...

    @domain.upcaster(
        event_type=OrderPlaced, from_version=1, to_version=2, deprecated="0.18"
    )
    class OrderPlacedV1ToV2:
        def upcast(self, data):
            return data

    class CartRepository(BaseEventSourcedRepository):
        pass

    domain.register(CartRepository, part_of=Cart, suppress_checks=(), deprecated="0.18")

    domain.init(traverse=False)
    return domain, locals()
