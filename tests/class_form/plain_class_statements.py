"""The plain kinds the class form declares, for the parity tests."""

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    Domain,
    DomainService,
    Event,
    EventHandler,
    EventSourcedRepository,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Repository,
    Subscriber,
    Upcaster,
    handle,
    read,
)
from protean.fields import Identifier, String


def build_with_class_statements():
    domain = Domain(name="Shop")

    class Order(Aggregate, domain=domain, stream_category="orders"):
        name = String()

    class Cart(Aggregate, domain=domain, event_sourced=True, stream_category="carts"):
        name = String()

    class PlaceOrder(Command, domain=domain, part_of=Order):
        name = String()

    class OrderPlaced(Event, domain=domain, part_of=Order, version=2):
        order_id = Identifier(required=True)

    class OrderSummary(Projection, domain=domain):
        order_id = Identifier(identifier=True)
        name = String()

    class GetOrder(Query, domain=domain, part_of=OrderSummary):
        order_id = Identifier()

    class OrderService(
        ApplicationService,
        domain=domain,
        part_of=Order,
        suppress_checks=(),
        deprecated="0.18",
    ):
        pass

    class Pricing(
        DomainService,
        domain=domain,
        part_of=[Order, Cart],
        suppress_checks=(),
        deprecated="0.18",
    ):
        pass

    class OrderCommands(
        CommandHandler,
        domain=domain,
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
    ):
        @handle(PlaceOrder)
        def place(self, command): ...

    class OrderEvents(
        EventHandler,
        domain=domain,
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
    ):
        @handle(OrderPlaced)
        def placed(self, event): ...

    class OrderSummaryProjector(
        Projector,
        domain=domain,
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
    ):
        @handle(OrderPlaced)
        def placed(self, event): ...

    class OrderQueries(
        QueryHandler,
        domain=domain,
        part_of=OrderSummary,
        suppress_checks=(),
        deprecated="0.18",
    ):
        @read(GetOrder)
        def get(self, query): ...

    class OrderRepository(
        Repository,
        domain=domain,
        part_of=Order,
        database_type="memory",
        suppress_checks=(),
        deprecated="0.18",
    ):
        pass

    class OrderModel(
        DatabaseModel,
        domain=domain,
        part_of=Order,
        database_type="memory",
        schema_name="orders",
        suppress_checks=(),
        deprecated="0.18",
    ):
        pass

    class Payments(
        Subscriber,
        domain=domain,
        broker="default",
        stream="payments",
        suppress_checks=(),
        idempotent=True,
        database="default",
        deprecated="0.18",
    ):
        def __call__(self, payload): ...

    class OrderPlacedV1ToV2(
        Upcaster,
        domain=domain,
        event_type=OrderPlaced,
        from_version=1,
        to_version=2,
        deprecated="0.18",
    ):
        def upcast(self, data):
            return data

    class CartRepository(
        EventSourcedRepository,
        domain=domain,
        part_of=Cart,
        suppress_checks=(),
        deprecated="0.18",
    ):
        pass

    domain.init(traverse=False)
    return domain, locals()
