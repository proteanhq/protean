from protean import Aggregate, Event, EventHandler, Subscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils.mixins import handle


class Order(Aggregate):
    name = String()


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    client_id = Identifier()


class Return(Aggregate, stream_category="all_orders"):
    reason = String()


class ReturnRequested(Event, part_of=Return):
    return_id = Identifier(required=True)


received: list[str] = []


class ReportHandler(EventHandler, stream_category="all_orders"):
    @handle("$any")
    def record(self, event):
        received.append(event.return_id)


class ReportHandlerOnAllStream(EventHandler, stream_category="$all"):
    @handle("$any")
    def record(self, event):
        received.append(event.return_id)


class ReportHandlerWithQualifiedCategory(
    EventHandler, stream_category="billing::invoice"
):
    @handle("$any")
    def record(self, event):
        received.append(event.return_id)


class ReportHandlerWithSourceStream(
    EventHandler, stream_category="$all", source_stream="user"
):
    @handle("$any")
    def record(self, event):
        received.append(event.return_id)


class ReportHandlerWithQualifiedSourceStream(
    EventHandler, stream_category="$all", source_stream="identity::user"
):
    @handle("$any")
    def record(self, event):
        received.append(event.return_id)


class OrderHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderHandlerWithStringPartOf(EventHandler, part_of="Order"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderHandlerWithSequentialBy(
    EventHandler, stream_category="order", sequential_by="client_id"
):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class ExternalSubscriber(Subscriber, stream="payments"):
    def __call__(self, payload: dict) -> None:
        pass


def test_a_bare_category_gets_the_domain_prefix(test_domain):
    test_domain.register(ReportHandler)

    assert ReportHandler.meta_.stream_category == "test::all_orders"


def test_all_stays_as_written(test_domain):
    test_domain.register(ReportHandlerOnAllStream)

    assert ReportHandlerOnAllStream.meta_.stream_category == "$all"


def test_a_qualified_category_stays_as_written(test_domain):
    test_domain.register(ReportHandlerWithQualifiedCategory)

    assert (
        ReportHandlerWithQualifiedCategory.meta_.stream_category == "billing::invoice"
    )


def test_a_category_derived_from_part_of_is_not_prefixed_twice(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderHandler)

    assert OrderHandler.meta_.stream_category == "test::order"
    assert OrderHandler.meta_.stream_category == Order.meta_.stream_category


def test_a_handler_registered_before_its_aggregate_gets_the_same_category(
    test_domain,
):
    test_domain.register(OrderHandler)
    test_domain.register(Order)

    assert OrderHandler.meta_.stream_category == "test::order"
    assert Order.meta_.stream_category == "test::order"


def test_a_string_part_of_resolves_to_the_prefixed_aggregate_category(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderHandlerWithStringPartOf)
    test_domain.init(traverse=False)

    assert OrderHandlerWithStringPartOf.meta_.part_of is Order
    assert OrderHandlerWithStringPartOf.meta_.stream_category == "test::order"


def test_a_subscriber_stream_is_not_prefixed(test_domain):
    test_domain.register(ExternalSubscriber)

    assert ExternalSubscriber.meta_.stream == "payments"


def test_a_bare_category_reads_the_aggregate_with_that_category(test_domain):
    received.clear()
    test_domain.config["event_processing"] = "async"
    test_domain.register(Return)
    test_domain.register(ReturnRequested)
    test_domain.register(ReportHandler)
    test_domain.init(traverse=False)

    returned = Return(reason="damaged")
    returned.raise_(ReturnRequested(return_id=returned.id))
    test_domain.repository_for(Return).add(returned)

    Engine(domain=test_domain, test_mode=True).run()

    assert received == [returned.id]


def test_an_explicit_category_matches_the_partition_key_of_its_events(test_domain):
    """The subscription factory looks up the handler's category in the partition key map.

    The map is keyed by the category the events are written to.
    """
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderHandlerWithSequentialBy)
    test_domain.init(traverse=False)

    assert test_domain._partition_keys == {"test::order": "client_id"}
    assert (
        OrderHandlerWithSequentialBy.meta_.stream_category
        in test_domain._partition_keys
    )


def test_a_bare_source_stream_gets_the_domain_prefix(test_domain):
    test_domain.register(ReportHandlerWithSourceStream)

    assert ReportHandlerWithSourceStream.meta_.source_stream == "test::user"


def test_a_qualified_source_stream_stays_as_written(test_domain):
    test_domain.register(ReportHandlerWithQualifiedSourceStream)

    assert (
        ReportHandlerWithQualifiedSourceStream.meta_.source_stream == "identity::user"
    )
