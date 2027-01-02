from types import SimpleNamespace
from unittest.mock import patch

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
)
from protean.fields import auto
from protean.server.engine import Engine
from protean.utils.dlq import (
    SubscriptionInfo,
    _infer_stream_category,
    _is_partitioned_process_manager,
    collect_dlq_stream_brokers,
    collect_dlq_streams,
    collect_failed_streams,
    command_dispatcher_fqn,
    discover_subscriptions,
    failed_positions_stream,
)
from protean.utils.mixins import handle


class Order(Aggregate):
    name: str


class OrderPlaced(Event, part_of=Order):
    order_id: str


class OrderEventHandler(EventHandler, part_of=Order):
    pass


class User(Aggregate):
    name: str


class UserRegistered(Event, part_of=User):
    user_id: str


class UserHandler(EventHandler, part_of=User):
    pass


class Account(Aggregate):
    name: str


class AccountCreated(Event, part_of=Account):
    account_id: str


class AccountHandler1(EventHandler, part_of=Account):
    pass


class AccountHandler2(EventHandler, part_of=Account):
    pass


class Invoice(Aggregate):
    amount: float


class CreateInvoice(Command, part_of=Invoice):
    amount: float


class InvoiceCommandHandler(CommandHandler, part_of=Invoice):
    pass


class Product(Aggregate):
    name: str


class ProductCreated(Event, part_of=Product):
    name: str


class ProductListing(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = None


class ProductProjector(Projector, projector_for=ProductListing, aggregates=[Product]):
    pass


class Booking(Aggregate):
    code: str


class BookingMade(Event, part_of=Booking):
    code: str


class InvoiceWithCode(Aggregate):
    code: str


class InvoiceIssued(Event, part_of=InvoiceWithCode):
    code: str


class BookingProcessManager(
    ProcessManager,
    stream_categories=[
        "test_dlq_discovery::booking",
        "test_dlq_discovery::invoice",
    ],
):
    @handle(BookingMade, start=True, correlate="code")
    def on_made(self, event):
        pass

    @handle(InvoiceIssued, correlate="code")
    def on_issued(self, event):
        pass


class ShipmentWithCode(Aggregate):
    code: str


class ShipmentBooked(Event, part_of=ShipmentWithCode):
    code: str


class ShipmentProcessManager(
    ProcessManager,
    stream_categories=["test_dlq_discovery::shipment"],
    sequential_by=True,
):
    @handle(ShipmentBooked, start=True, correlate="code")
    def on_booked(self, event):
        pass


class Shipment(Aggregate):
    tracking: str


class ShipmentCreated(Event, part_of=Shipment):
    tracking: str


class ShipmentHandler(EventHandler, part_of=Shipment):
    pass


class Ticket(Aggregate):
    title: str


class TicketOpened(Event, part_of=Ticket):
    title: str


class TicketHandler(EventHandler, part_of=Ticket):
    pass


class Cart(Aggregate):
    item: str


class CartUpdated(Event, part_of=Cart):
    item: str


class CartHandler(EventHandler, part_of=Cart, stream_category="all_carts"):
    pass


class Warehouse(Aggregate):
    location: str


class WarehouseCreated(Event, part_of=Warehouse):
    location: str


class WarehouseHandler(EventHandler, part_of=Warehouse):
    pass


class PaymentWebhookSubscriber(Subscriber, stream="payment_events"):
    def __call__(self, data: dict):
        pass


class ExternalSubscriber(Subscriber, stream="ext_events"):
    def __call__(self, data: dict):
        pass


class WebhookSub(Subscriber, stream="webhooks"):
    def __call__(self, data: dict):
        pass


class InvoiceWithStringAmount(Aggregate):
    amount: str


class InvoiceRaised(Event, part_of=InvoiceWithStringAmount):
    amount: str


class CreateInvoiceWithStringAmount(Command, part_of=InvoiceWithStringAmount):
    amount: str


class InvoiceWithStringAmountCommandHandler(
    CommandHandler, part_of=InvoiceWithStringAmount
):
    @handle(CreateInvoiceWithStringAmount)
    def create(self, command):
        pass


class InvoiceEventHandler(EventHandler, part_of=InvoiceWithStringAmount):
    @handle(InvoiceRaised)
    def on_raised(self, event):
        pass


class InvoiceListing(Projection):
    id: str = auto(identifier=True)
    amount: str | None = None


class InvoiceProjector(
    Projector,
    projector_for=InvoiceListing,
    aggregates=[InvoiceWithStringAmount],
):
    @handle(InvoiceRaised)
    def project(self, event):
        pass


class InvoiceProcessManager(
    ProcessManager,
    stream_categories=["test_dlq_discovery::invoice"],
):
    @handle(InvoiceRaised, start=True, correlate="amount")
    def on_raised(self, event):
        pass


class OrderWithTotal(Aggregate):
    total: str


class PlaceOrder(Command, part_of=OrderWithTotal):
    total: str


class OrderCommandHandler(CommandHandler, part_of=OrderWithTotal):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class AccountWithBalance(Aggregate):
    balance: str


class Debit(Command, part_of=AccountWithBalance):
    amount: str


class Credit(Command, part_of=AccountWithBalance):
    amount: str


class DebitHandler(CommandHandler, part_of=AccountWithBalance):
    @handle(Debit)
    def debit(self, command):
        pass


class CreditHandler(CommandHandler, part_of=AccountWithBalance):
    @handle(Credit)
    def credit(self, command):
        pass


class Widget(Aggregate):
    name: str


class WidgetMade(Event, part_of=Widget):
    name: str


class WidgetHandler(EventHandler, part_of=Widget):
    @handle(WidgetMade)
    def on_made(self, event):
        pass


class WebhookSubscriber(Subscriber, stream="external"):
    def __call__(self, data: dict):
        pass


@pytest.mark.no_test_domain
class TestDiscoverSubscriptions:
    def test_discover_subscriptions_with_event_handlers(self):
        domain = Domain(__file__, "TestDLQ")
        try:
            domain.register(Order)
            domain.register(OrderPlaced)
            domain.register(OrderEventHandler)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            assert len(infos) >= 1

            order_info = next(
                (i for i in infos if "OrderEventHandler" in i.handler_name), None
            )
            assert order_info is not None
            assert order_info.dlq_stream.endswith(":dlq")
            # Priority lanes are off by default.
            assert order_info.backfill_dlq_stream is None
            # An event handler owns its stream directly, so it names itself.
            assert order_info.subscription_fqn == order_info.handler_fqn
        finally:
            domain.close()

    def test_discover_subscriptions_empty_domain(self):
        domain = Domain(__file__, "EmptyDLQ")
        domain.init(traverse=False)

        infos = discover_subscriptions(domain)
        assert infos == []

    def test_collect_dlq_streams(self):
        domain = Domain(__file__, "TestCollect")
        try:
            domain.register(User)
            domain.register(UserRegistered)
            domain.register(UserHandler)
            domain.init(traverse=False)

            streams = collect_dlq_streams(domain)
            assert len(streams) >= 1
            assert all(s.endswith(":dlq") for s in streams)
        finally:
            domain.close()

    def test_collect_dlq_streams_deduplicates(self):
        domain = Domain(__file__, "TestDedup")
        try:
            domain.register(Account)
            domain.register(AccountCreated)
            domain.register(AccountHandler1)
            domain.register(AccountHandler2)
            domain.init(traverse=False)

            streams = collect_dlq_streams(domain)
            # Both handlers read the same stream, so its DLQ stream appears once.
            dlq_stream_count = sum(1 for s in streams if "account" in s.lower())
            assert dlq_stream_count == 1
        finally:
            domain.close()

    def test_discover_subscriptions_with_command_handlers(self):
        domain = Domain(__file__, "TestCmdHandler")
        try:
            domain.register(Invoice)
            domain.register(CreateInvoice)
            domain.register(InvoiceCommandHandler)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            cmd_info = next(
                (i for i in infos if "InvoiceCommandHandler" in i.handler_name), None
            )
            assert cmd_info is not None
            assert "invoice" in cmd_info.stream_category
            assert cmd_info.dlq_stream.endswith(":dlq")
        finally:
            domain.close()

    def test_discover_subscriptions_with_projectors(self):
        domain = Domain(__file__, "TestProjector")
        try:
            domain.register(Product)
            domain.register(ProductCreated)
            domain.register(ProductListing)
            domain.register(ProductProjector)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            proj_info = next(
                (i for i in infos if "ProductProjector" in i.handler_name), None
            )
            assert proj_info is not None
            assert proj_info.dlq_stream.endswith(":dlq")
            assert "product" in proj_info.stream_category
            # The CLI reads the kind from the info to name the target in its output.
            assert proj_info.is_projector is True
            assert proj_info.is_command_handler is False
        finally:
            domain.close()

    def test_discover_subscriptions_with_process_managers(self):
        domain = Domain(__file__, "TestPM")
        try:
            domain.register(Booking)
            domain.register(BookingMade)
            domain.register(InvoiceWithCode)
            domain.register(InvoiceIssued)
            domain.register(BookingProcessManager)
            domain.init(traverse=False)

            infos = [
                i
                for i in discover_subscriptions(domain)
                if i.handler_name == "BookingProcessManager"
            ]
            # The engine wires one subscription per subscribed category.
            assert {i.stream_category for i in infos} == {
                "test_dlq_discovery::booking",
                "test_dlq_discovery::invoice",
            }
            for info in infos:
                assert info.is_process_manager is True
                assert info.is_command_handler is False
                # A process manager owns its stream directly, so it names itself.
                assert info.subscription_fqn == info.handler_fqn

            streams = {stream for _info, stream in collect_failed_streams(domain)}
            for info in infos:
                assert (
                    failed_positions_stream(info.handler_fqn, info.stream_category)
                    in streams
                )
        finally:
            domain.close()

    def test_partitioned_process_manager_is_excluded(self):
        """A partitioned process manager has no per-category failed stream.

        Under a partitioning broker, the engine gives a `sequential_by` process
        manager one broker-backed subscription across its categories.
        """
        domain = Domain(__file__, "TestPartitionedPM")
        try:
            domain.register(ShipmentWithCode)
            domain.register(ShipmentBooked)
            domain.register(ShipmentProcessManager)
            domain.init(traverse=False)

            # The inline broker does not partition, so the process manager is a
            # plain per-category subscription and discovery keeps it.
            assert any(
                i.handler_name == "ShipmentProcessManager"
                for i in discover_subscriptions(domain)
            )

            with patch(
                "protean.server.subscription.factory.broker_supports_partitioning",
                return_value=True,
            ):
                infos = discover_subscriptions(domain)
                assert not [
                    i for i in infos if i.handler_name == "ShipmentProcessManager"
                ]

                # A process manager is partitioned only when it sets
                # `sequential_by` and lists at least one stream category.
                # `_is_partitioned_process_manager` checks the same two conditions
                # as the engine.
                no_categories = SimpleNamespace(
                    meta_=SimpleNamespace(sequential_by=True, stream_categories=[])
                )
                assert _is_partitioned_process_manager(domain, no_categories) is False
        finally:
            domain.close()

    def test_discover_subscriptions_with_priority_lanes(self):
        domain = Domain(__file__, "TestLanes")
        domain.config["outbox"]["enabled"] = True
        domain.config["server"] = {
            "priority_lanes": {
                "enabled": True,
                "backfill_suffix": "backfill",
            }
        }
        try:
            domain.register(Shipment)
            domain.register(ShipmentCreated)
            domain.register(ShipmentHandler)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            ship_info = next(
                (i for i in infos if "ShipmentHandler" in i.handler_name), None
            )
            assert ship_info is not None
            assert ship_info.dlq_stream.endswith(":dlq")
            assert ship_info.backfill_dlq_stream is not None
            assert ship_info.backfill_dlq_stream.endswith(":backfill:dlq")
        finally:
            domain.close()

    def test_collect_dlq_streams_includes_backfill_when_lanes_enabled(self):
        domain = Domain(__file__, "TestLanesCollect")
        domain.config["outbox"]["enabled"] = True
        domain.config["server"] = {
            "priority_lanes": {
                "enabled": True,
                "backfill_suffix": "backfill",
            }
        }
        try:
            domain.register(Ticket)
            domain.register(TicketOpened)
            domain.register(TicketHandler)
            domain.init(traverse=False)

            streams = collect_dlq_streams(domain)
            assert len(streams) == 2
            assert any(s.endswith(":backfill:dlq") for s in streams)
            primary = [s for s in streams if not s.endswith(":backfill:dlq")]
            assert len(primary) == 1
            assert primary[0].endswith(":dlq")
        finally:
            domain.close()

    def test_infer_stream_category_no_meta(self):
        class NoMeta:
            pass

        assert _infer_stream_category(NoMeta) is None

    def test_infer_stream_category_with_explicit_stream(self):
        domain = Domain(__file__, "TestInfer")
        try:
            domain.register(Cart)
            domain.register(CartUpdated)
            domain.register(CartHandler)
            domain.init(traverse=False)

            assert _infer_stream_category(CartHandler) == "testinfer::all_carts"
        finally:
            domain.close()

    def test_infer_stream_category_via_part_of(self):
        domain = Domain(__file__, "TestInferPartOf")
        try:
            domain.register(Warehouse)
            domain.register(WarehouseCreated)
            domain.register(WarehouseHandler)
            domain.init(traverse=False)

            stream_cat = _infer_stream_category(WarehouseHandler)
            assert stream_cat is not None
            assert "warehouse" in stream_cat
        finally:
            domain.close()

    def test_infer_stream_category_no_part_of(self):
        class FakeMeta:
            stream_category = None
            part_of = None

        class FakeHandler:
            meta_ = FakeMeta()

        assert _infer_stream_category(FakeHandler) is None

    def test_discover_subscriptions_includes_subscribers(self):
        domain = Domain(__file__, "TestSubscribers")
        try:
            domain.register(PaymentWebhookSubscriber)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            sub_info = next(
                (i for i in infos if "PaymentWebhookSubscriber" in i.handler_name),
                None,
            )
            assert sub_info is not None
            assert sub_info.stream_category == "payment_events"
            assert sub_info.dlq_stream == "payment_events:dlq"
            # Subscribers get no priority lanes.
            assert sub_info.backfill_dlq_stream is None
        finally:
            domain.close()

    def test_discover_subscriptions_subscriber_deduplication(self):
        domain = Domain(__file__, "TestSubDedup")
        try:
            domain.register(ExternalSubscriber)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            sub_infos = [i for i in infos if "ExternalSubscriber" in i.handler_name]
            assert len(sub_infos) == 1
        finally:
            domain.close()

    def test_collect_dlq_streams_includes_subscriber_dlqs(self):
        domain = Domain(__file__, "TestSubCollect")
        try:
            domain.register(WebhookSub)
            domain.init(traverse=False)

            streams = collect_dlq_streams(domain)
            assert "webhooks:dlq" in streams
        finally:
            domain.close()


class OrdersFeed(Subscriber, stream="testdlqbrokers::orders", broker="external"):
    def __call__(self, payload: dict) -> None:
        pass


class OrdersFeedAudit(Subscriber, stream="testdlqbrokers::orders", broker="external"):
    def __call__(self, payload: dict) -> None:
        pass


class OrdersHandler(EventHandler, stream_category="orders"):
    pass


@pytest.mark.no_test_domain
class TestCollectDLQBrokers:
    @pytest.fixture
    def domain(self):
        domain = Domain(name="TestDLQBrokers")
        domain.config["brokers"] = {
            "external": {"provider": "inline"},
            "default": {"provider": "inline"},
        }
        domain.config["server"]["priority_lanes"] = {"enabled": True}
        for element in (OrdersHandler, OrdersFeed, OrdersFeedAudit):
            domain.register(element)
        domain.init(traverse=False)
        yield domain
        domain.close()

    def test_each_stream_is_paired_once_with_the_broker_that_holds_it(self, domain):
        assert collect_dlq_stream_brokers(domain) == [
            ("testdlqbrokers::orders:dlq", "default"),
            ("testdlqbrokers::orders:backfill:dlq", "default"),
            ("testdlqbrokers::orders:dlq", "external"),
        ]

    def test_a_stream_category_selects_only_its_own_streams(self, domain):
        domain.register(WebhookSub)
        domain.init(traverse=False)

        assert collect_dlq_stream_brokers(domain, "testdlqbrokers::orders") == [
            ("testdlqbrokers::orders:dlq", "default"),
            ("testdlqbrokers::orders:backfill:dlq", "default"),
            ("testdlqbrokers::orders:dlq", "external"),
        ]
        assert collect_dlq_stream_brokers(domain, "webhooks") == [
            ("webhooks:dlq", "default")
        ]
        assert collect_dlq_stream_brokers(domain, "testdlqbrokers::other") == []

    def test_a_stream_name_on_two_brokers_is_listed_once(self, domain):
        assert collect_dlq_streams(domain) == [
            "testdlqbrokers::orders:dlq",
            "testdlqbrokers::orders:backfill:dlq",
        ]


@pytest.mark.parametrize(
    "backfill, expected",
    [
        ("orders:backfill:dlq", ["orders:dlq", "orders:backfill:dlq"]),
        (None, ["orders:dlq"]),
    ],
    ids=["backfill_present", "backfill_none"],
)
def test_dlq_streams_lists_the_backfill_stream_only_when_present(backfill, expected):
    info = SubscriptionInfo(
        handler_name="TestHandler",
        handler_fqn="test.TestHandler",
        stream_category="orders",
        dlq_stream="orders:dlq",
        backfill_dlq_stream=backfill,
        broker_name="default",
    )
    assert info.dlq_streams == expected


def _real_failed_streams(domain: Domain) -> set[str]:
    """Return the failed-positions streams that the engine's subscriptions use.

    The helper builds the subscriptions as `protean server` does. The
    `eventstore dlq` CLI must find the same streams.
    """
    engine = Engine(domain=domain, test_mode=True)
    try:
        return {
            sub.failed_positions_stream
            for sub in engine._subscriptions.values()
            if getattr(sub, "failed_positions_stream", None)
        }
    finally:
        engine.loop.close()


@pytest.mark.no_test_domain
class TestCollectFailedStreams:
    def test_matches_engine_subscriptions_across_handler_types(self):
        """The CLI's failed streams equal the streams the engine's subscriptions use.

        The domain holds every event-store handler kind. The engine wraps a
        command handler in a `CommandDispatcher`, whose stream name differs from
        the handler class's. A handler kind that discovery leaves out would leave
        its exhausted positions unreachable.
        """
        domain = Domain(__file__, "TestNoDrift")
        try:
            domain.register(InvoiceWithStringAmount)
            domain.register(InvoiceRaised)
            domain.register(CreateInvoiceWithStringAmount)
            domain.register(InvoiceWithStringAmountCommandHandler)
            domain.register(InvoiceEventHandler)
            domain.register(InvoiceListing)
            domain.register(InvoiceProjector)
            domain.register(InvoiceProcessManager)
            domain.init(traverse=False)

            derived = {stream for _info, stream in collect_failed_streams(domain)}
            assert derived, "expected at least one failed stream"
            assert derived == _real_failed_streams(domain)
        finally:
            domain.close()

    def test_command_handler_stream_uses_dispatcher_name(self):
        """The dispatcher fqn keys a command handler's failed stream.

        The engine wraps a command stream's handlers in one `CommandDispatcher`,
        so the failed-positions stream carries the dispatcher fqn. A stream named
        from the handler class fqn never exists.
        """
        domain = Domain(__file__, "TestCmdStream")
        try:
            domain.register(OrderWithTotal)
            domain.register(PlaceOrder)
            domain.register(OrderCommandHandler)
            domain.init(traverse=False)

            pairs = collect_failed_streams(domain)
            cmd = next(p for p in pairs if p[0].is_command_handler)
            info, stream = cmd
            category = info.stream_category
            expected = failed_positions_stream(
                command_dispatcher_fqn(category), category
            )
            assert stream == expected
            assert stream != failed_positions_stream(info.handler_fqn, category)
            # CLI output names the dispatcher, the subscription that wrote the
            # records.
            assert info.subscription_fqn == command_dispatcher_fqn(category)
            assert info.subscription_fqn != info.handler_fqn
        finally:
            domain.close()

    def test_command_handlers_sharing_category_collapse_to_one_stream(self):
        domain = Domain(__file__, "TestCmdShare")
        try:
            domain.register(AccountWithBalance)
            domain.register(Debit)
            domain.register(Credit)
            domain.register(DebitHandler)
            domain.register(CreditHandler)
            domain.init(traverse=False)

            cmd_streams = [s for info, s in collect_failed_streams(domain)]
            assert len(set(cmd_streams)) == len(cmd_streams)
            assert set(cmd_streams) == _real_failed_streams(domain)
        finally:
            domain.close()

    def test_excludes_broker_subscribers(self):
        """Broker subscribers have no event-store failed stream."""
        domain = Domain(__file__, "TestBrokerExcluded")
        try:
            domain.register(Widget)
            domain.register(WidgetMade)
            domain.register(WidgetHandler)
            domain.register(WebhookSubscriber)
            domain.init(traverse=False)

            infos = [info for info, _ in collect_failed_streams(domain)]
            names = {info.handler_name for info in infos}
            assert "WidgetHandler" in names
            assert "WebhookSubscriber" not in names
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestDiscoverSubscriptionsKeepsTheFirstDuplicate:
    def test_a_class_found_twice_on_one_stream_keeps_its_first_kind(self, monkeypatch):
        domain = Domain(__file__, "TestFirstWins")
        try:
            domain.register(Order)
            domain.register(OrderEventHandler)
            domain.init(traverse=False)

            # List the event handler under projectors as well, on the same stream
            # category, so discovery meets the same (handler, stream) pair twice.
            handlers = domain.registry._elements["EVENT_HANDLER"]
            domain.registry._elements["PROJECTOR"] = dict(handlers)
            category = OrderEventHandler.meta_.stream_category
            monkeypatch.setattr(
                OrderEventHandler.meta_, "stream_categories", [category], raising=False
            )

            infos = [
                i
                for i in discover_subscriptions(domain)
                if i.handler_name == "OrderEventHandler"
            ]

            assert len(infos) == 1
            assert infos[0].stream_category == category
            assert infos[0].is_projector is False
        finally:
            domain.close()
