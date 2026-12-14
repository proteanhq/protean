"""The publishing side of ``sequential_by`` partition keys (ADR-0028).

The consumer side (ownership lease, fencing, reclaim) is out of scope here.
"""

from types import SimpleNamespace

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
)
from protean._deprecation import RemovedInProtean020Warning
from protean.core.projector import on
from protean.core.unit_of_work import UnitOfWork
from protean.domain import Domain
from protean.domain.handler_setup import HandlerConfigurator
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, Integer, String
from protean.port.broker import BrokerCapabilities
from protean.utils.mixins import handle


class Order(Aggregate):
    client_id: String(max_length=50)

    def place(self, client_id):
        self.client_id = client_id
        self.raise_(OrderPlaced(order_id=str(self.id), client_id=client_id))


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier()
    client_id: String(max_length=50)


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier()
    client_id: String(max_length=50)


class Widget(Aggregate):
    label: String(max_length=50)

    def create(self, label):
        self.label = label
        self.raise_(WidgetCreated(widget_id=str(self.id), label=label))


class WidgetCreated(Event, part_of=Widget):
    widget_id: Identifier()
    label: String(max_length=50)


class Account(Aggregate):
    tenant: Integer()

    def open(self, tenant):
        self.tenant = tenant
        self.raise_(AccountOpened(account_id=str(self.id), tenant=tenant))


class AccountOpened(Event, part_of=Account):
    account_id: Identifier()
    tenant: Integer()


class Product(Aggregate):
    product_id: Identifier()


class ProductCreated(Event, part_of=Product):
    product_id: Identifier()
    sku: String(max_length=50)


class ProductActivated(Event, part_of=Product):
    product_id: Identifier()
    sku: String(max_length=50)


class ProductRetired(Event, part_of=Product):
    product_id: Identifier()


class ProductSummary(Projection):
    product_id: Identifier(identifier=True)


class CreateWidget(Command, part_of=Widget):
    widget_id: Identifier()


class OrderEventHandler(EventHandler, part_of=Order, sequential_by="client_id"):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class OtherOrderEventHandler(EventHandler, part_of=Order, sequential_by="client_id"):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class OrderEventHandlerByOrderId(EventHandler, part_of=Order, sequential_by="order_id"):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class OrderEventHandlerWithMissingField(
    EventHandler, part_of=Order, sequential_by="nonexistent"
):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class PlainOrderHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass


class OrderCommandHandler(CommandHandler, part_of=Order, sequential_by="client_id"):
    @handle(PlaceOrder)
    def on_place(self, command):
        pass


class OrderCommandHandlerWithMissingField(
    CommandHandler, part_of=Order, sequential_by="nonexistent"
):
    @handle(PlaceOrder)
    def on_place(self, command):
        pass


class PlainCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def on_place(self, command):
        pass


class OrderPM(ProcessManager, sequential_by=True):
    order_id = Identifier(identifier=True)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        pass


class UnpartitionedOrderPM(ProcessManager, sequential_by=False):
    order_id = Identifier(identifier=True)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        pass


class PlainPM(ProcessManager):
    order_id = Identifier(identifier=True)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        pass


class OrderPMWithMissingCorrelateField(ProcessManager, sequential_by=True):
    order_id = Identifier(identifier=True)

    @handle(OrderPlaced, start=True, correlate={"order_id": "missing_field"})
    def on_placed(self, event):
        pass


# A list is truthy, so handler wiring accepts it, but it names no field to
# partition by.
class ListCorrelatePM(ProcessManager, sequential_by=True):
    order_id = Identifier(identifier=True)

    @handle(OrderPlaced, start=True, correlate=["order_id"])
    def on_placed(self, event):
        pass


class MixedPM(ProcessManager, sequential_by=True):
    order_id = Identifier(identifier=True)

    @handle(OrderPlaced, start=True, correlate="order_id")
    def a_on_placed(self, event):
        pass

    @handle(CreateWidget, correlate="widget_id")
    def b_on_create(self, command):
        pass


class AccountEventHandler(EventHandler, part_of=Account, sequential_by="tenant"):
    @handle(AccountOpened)
    def on_opened(self, event):
        pass


class ProductSummaryProjector(
    Projector,
    projector_for=ProductSummary,
    aggregates=[Product],
    sequential_by="product_id",
):
    @on(ProductCreated)
    def on_created(self, event):
        pass

    @on(ProductActivated)
    def on_activated(self, event):
        pass


class UnpartitionedProductSummaryProjector(
    Projector, projector_for=ProductSummary, aggregates=[Product]
):
    @on(ProductCreated)
    def on_created(self, event):
        pass

    @on(ProductActivated)
    def on_activated(self, event):
        pass


class ProductSummaryProjectorOnStreamCategories(
    Projector,
    projector_for=ProductSummary,
    stream_categories=["other::cat"],
    sequential_by="product_id",
):
    @on(ProductCreated)
    def on_created(self, event):
        pass

    @on(ProductActivated)
    def on_activated(self, event):
        pass


class ProductSummaryProjectorWithMissingField(
    Projector,
    projector_for=ProductSummary,
    aggregates=[Product],
    sequential_by="missing",
):
    @on(ProductCreated)
    def on_created(self, event):
        pass


# Handler methods are discovered in name order, so the event without the field
# is checked second.
class ProductSummaryProjectorBySku(
    Projector,
    projector_for=ProductSummary,
    aggregates=[Product],
    sequential_by="sku",
):
    @on(ProductCreated)
    def a_on_created(self, event):
        pass

    @on(ProductRetired)
    def b_on_retired(self, event):
        pass


class WildcardProjector(
    Projector,
    projector_for=ProductSummary,
    aggregates=[Product],
    sequential_by="product_id",
):
    @on("$any")
    def on_any(self, event):
        pass

    @on(ProductCreated)
    def on_created(self, event):
        pass


class LooseProductCreated(Event, part_of="Product"):
    product_id: Identifier()


class LooseProjector(
    Projector,
    projector_for=ProductSummary,
    stream_categories=["test::product"],
    sequential_by="product_id",
):
    @on(LooseProductCreated)
    def on_created(self, event):
        pass


def _product_projector(sequential_by):
    class ProductSummaryProjector(
        Projector,
        projector_for=ProductSummary,
        aggregates=[Product],
        sequential_by=sequential_by,
    ):
        @on(ProductCreated)
        def on_created(self, event):
            pass

        @on(ProductActivated)
        def on_activated(self, event):
            pass

    return ProductSummaryProjector


def _product_event_handler(sequential_by):
    class ProductEventHandler(
        EventHandler, part_of=Product, sequential_by=sequential_by
    ):
        @handle(ProductCreated)
        def on_created(self, event):
            pass

    return ProductEventHandler


def _order_pm(sequential_by):
    class OrderPM(ProcessManager, sequential_by=sequential_by):
        order_id = Identifier(identifier=True)

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event):
            pass

    return OrderPM


def _register_product(domain):
    domain.register(Product)
    domain.register(ProductCreated)
    domain.register(ProductActivated)
    domain.register(ProductRetired)
    domain.register(ProductSummary)


class _StubBroker:
    """A fake broker with the members ``validate_sequential_by_capabilities`` reads.

    Its ``_adapter`` is not the inline broker, so the capability check applies to it.
    """

    def __init__(self, name: str, capabilities: BrokerCapabilities) -> None:
        self.name = name
        self._adapter = object()
        self.capabilities = capabilities


class TestOptionStorage:
    def test_event_handler_stores_sequential_by(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderEventHandler)
        test_domain.init(traverse=False)

        assert OrderEventHandler.meta_.sequential_by == "client_id"

    def test_event_handler_defaults_to_none(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(PlainOrderHandler)
        test_domain.init(traverse=False)

        assert PlainOrderHandler.meta_.sequential_by is None

    def test_command_handler_stores_sequential_by(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(OrderCommandHandler)
        test_domain.init(traverse=False)

        assert OrderCommandHandler.meta_.sequential_by == "client_id"

    def test_process_manager_stores_sequential_by(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderPM)
        test_domain.init(traverse=False)

        assert OrderPM.meta_.sequential_by is True


class TestFieldExistenceValidation:
    def test_missing_field_on_event_handler_raises(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderEventHandlerWithMissingField)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "nonexistent" in str(exc.value)

    def test_present_field_on_event_handler_passes(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderEventHandler)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys["test::order"] == "client_id"

    def test_missing_field_on_command_handler_raises(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(OrderCommandHandlerWithMissingField)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "nonexistent" in str(exc.value)

    def test_missing_correlate_field_on_pm_raises(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderPMWithMissingCorrelateField)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "missing_field" in str(exc.value)

    def test_pm_correlate_that_names_no_field_raises(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(ListCorrelatePM)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "has no usable `correlate` field" in str(exc.value)
        assert "ListCorrelatePM" in str(exc.value)

    def test_retried_init_rejects_a_pm_handler_on_a_command_again(self, test_domain):
        # A failed init leaves the event handler wired. The retry must still
        # reject the command handler.
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(Widget)
        test_domain.register(CreateWidget)
        test_domain.register(MixedPM)

        for _ in range(2):
            with pytest.raises(
                IncorrectUsageError, match="not associated with an event"
            ):
                test_domain.init(traverse=False)

    def test_pm_partitions_by_correlate_field(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderPM)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys["test::order"] == "order_id"

    @pytest.mark.parametrize(
        "value, enabled",
        [("order_id", True), (1, True), (["order_id"], True), ("", False), (0, False)],
    )
    def test_pm_non_boolean_is_deprecated_and_coerced(
        self, test_domain, value, enabled
    ):
        order_pm = _order_pm(value)
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(order_pm)

        with pytest.warns(RemovedInProtean020Warning) as caught:
            test_domain.init(traverse=False)

        message = str(caught[0].message)
        assert f"`sequential_by={value!r}` on Process Manager `OrderPM`" in message
        assert "Set `sequential_by=True`" in message
        assert order_pm.meta_.sequential_by is enabled
        expected = {"test::order": "order_id"} if enabled else {}
        assert test_domain._partition_keys == expected

    def test_pm_with_false_does_not_partition(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(UnpartitionedOrderPM)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {}


class TestOneKeyPerCategory:
    def test_conflicting_keys_on_same_category_raise(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderEventHandler)
        test_domain.register(OrderEventHandlerByOrderId)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "conflicting" in str(exc.value).lower()

    def test_same_key_on_same_category_passes(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderEventHandler)
        test_domain.register(OtherOrderEventHandler)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys["test::order"] == "client_id"


def _init_domain_with_partitioned_handler(name):
    domain = Domain(name=name)

    class OrderEventHandler(
        EventHandler, domain=domain, part_of=Order, sequential_by="client_id"
    ):
        @handle(OrderPlaced)
        def on_placed(self, event):
            pass

    domain.register(Order)
    domain.register(OrderPlaced)
    with domain.domain_context():
        domain.init(traverse=False)
    return domain


class TestCapabilityGating:
    def test_inline_broker_is_accepted_as_noop(self):
        # The default broker is the single-threaded inline broker, which lacks
        # STREAM_PARTITIONING but is the no-op exception, so init() must pass.
        domain = _init_domain_with_partitioned_handler("CapInline")
        try:
            assert domain._partition_keys == {"capinline::order": "client_id"}
        finally:
            domain.close()

    def test_non_partitioning_broker_raises(self):
        domain = _init_domain_with_partitioned_handler("CapNoPart")
        try:
            domain.brokers._brokers["default"] = _StubBroker(
                "default", BrokerCapabilities.RELIABLE_MESSAGING
            )
            with pytest.raises(IncorrectUsageError) as exc:
                domain._handler_configurator.validate_sequential_by_capabilities()
            assert "STREAM_PARTITIONING" in str(exc.value)
        finally:
            domain.close()

    def test_partitioning_broker_passes(self):
        domain = _init_domain_with_partitioned_handler("CapPart")
        try:
            domain.brokers._brokers["default"] = _StubBroker(
                "default", BrokerCapabilities.STREAM_PARTITIONING
            )
            domain._handler_configurator.validate_sequential_by_capabilities()
            assert domain._partition_keys == {"cappart::order": "client_id"}
        finally:
            domain.close()


def _make_outbox_domain(name, backfill_suffix="backfill"):
    config = {
        "enable_outbox": True,
        "server": {
            "default_subscription_type": "stream",
            "priority_lanes": {"backfill_suffix": backfill_suffix},
        },
    }
    domain = Domain(name=name, config=config)

    class OrderEventHandler(
        EventHandler, domain=domain, part_of=Order, sequential_by="client_id"
    ):
        @handle(OrderPlaced)
        def on_placed(self, event):
            pass

    domain.register(Order)
    domain.register(OrderPlaced)
    domain.register(Widget)
    domain.register(WidgetCreated)
    domain.init(traverse=False)
    return domain


@pytest.mark.database
class TestUnitOfWorkExtraction:
    def test_partitioned_event_stores_key(self):
        domain = _make_outbox_domain("UoWStore")
        try:
            with domain.domain_context():
                order = Order(client_id="placeholder")
                order.place("client-1")
                with UnitOfWork():
                    domain.repository_for(Order).add(order)

                outbox_repo = domain._get_outbox_repo("default")
                rows = [
                    r
                    for r in outbox_repo.find_unprocessed()
                    if r.type == OrderPlaced.__type__
                ]
                assert len(rows) == 1, "Expected exactly one OrderPlaced outbox row"
                assert rows[0].partition_key == "client-1"
        finally:
            domain.close()

    def test_non_string_key_is_coerced_to_its_string_form(self):
        # The row stores the int `7` as `"7"`, so the `{category}:{key}` stream
        # segment stays a stable string.
        config = {
            "enable_outbox": True,
            "server": {
                "default_subscription_type": "stream",
                "priority_lanes": {"backfill_suffix": "backfill"},
            },
        }
        domain = Domain(name="UoWIntKey", config=config)
        try:
            domain.register(Account)
            domain.register(AccountOpened)
            domain.register(AccountEventHandler)
            domain.init(traverse=False)

            with domain.domain_context():
                account = Account(tenant=0)
                account.open(7)
                with UnitOfWork():
                    domain.repository_for(Account).add(account)

                outbox_repo = domain._get_outbox_repo("default")
                rows = [
                    r
                    for r in outbox_repo.find_unprocessed()
                    if r.type == AccountOpened.__type__
                ]
                assert len(rows) == 1, "Expected exactly one AccountOpened outbox row"
                assert rows[0].partition_key == "7"
        finally:
            domain.close()

    def test_non_partitioned_event_leaves_key_none(self):
        domain = _make_outbox_domain("UoWNone")
        try:
            with domain.domain_context():
                widget = Widget(label="placeholder")
                widget.create("blue")
                with UnitOfWork():
                    domain.repository_for(Widget).add(widget)

                outbox_repo = domain._get_outbox_repo("default")
                rows = [
                    r
                    for r in outbox_repo.find_unprocessed()
                    if r.type == WidgetCreated.__type__
                ]
                assert len(rows) == 1, "Expected exactly one WidgetCreated outbox row"
                assert rows[0].partition_key is None
        finally:
            domain.close()


@pytest.mark.database
class TestUnitOfWorkKeyRejection:
    @pytest.mark.parametrize(
        ("bad_value", "backfill_suffix"),
        [
            (None, "backfill"),
            ("", "backfill"),
            ("has:colon", "backfill"),
            ("dlq", "backfill"),
            ("mybackfill", "mybackfill"),
            ("__partitions__", "backfill"),
            ("__whatever__", "backfill"),
        ],
    )
    def test_invalid_key_fails_and_creates_no_row(self, bad_value, backfill_suffix):
        domain = _make_outbox_domain(
            f"UoWReject{abs(hash((bad_value, backfill_suffix)))}",
            backfill_suffix=backfill_suffix,
        )
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")
                before = len(outbox_repo.find_unprocessed())

                order = Order(client_id="placeholder")
                order.place(bad_value)

                with pytest.raises(ValidationError):
                    with UnitOfWork():
                        domain.repository_for(Order).add(order)

                after = len(outbox_repo.find_unprocessed())
                assert after == before, "A rejected key must create no outbox row"
        finally:
            domain.close()


class TestNonPartitionedHandlersSkipped:
    def test_plain_command_handler_is_skipped(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(PlainCommandHandler)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {}

    def test_plain_process_manager_is_skipped(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderPlaced)
        test_domain.register(PlainPM)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {}


class TestCapabilityGateNoBroker:
    def test_gate_returns_when_no_broker_resolves(self):
        domain = _init_domain_with_partitioned_handler("CapNoBroker")
        try:
            assert domain._partition_keys  # precondition: past the empty-map guard
            domain.brokers._brokers.clear()

            domain._handler_configurator.validate_sequential_by_capabilities()
        finally:
            domain.close()


class TestStaticHelperEdges:
    def test_event_published_category_none_when_part_of_unset(self):
        ev = SimpleNamespace(meta_=SimpleNamespace(part_of=None))
        assert HandlerConfigurator._event_published_category(ev) is None

    def test_event_published_category_none_when_part_of_is_string(self):
        # An unresolved string reference carries no meta_ to read a category off.
        ev = SimpleNamespace(meta_=SimpleNamespace(part_of="Order"))
        assert HandlerConfigurator._event_published_category(ev) is None

    def test_correlate_field_resolves_string_and_dict(self):
        assert HandlerConfigurator._correlate_field("order_id") == "order_id"
        assert HandlerConfigurator._correlate_field({"pm_id": "order_id"}) == "order_id"

    def test_correlate_field_none_for_none_spec(self):
        assert HandlerConfigurator._correlate_field(None) is None

    def test_correlate_field_none_for_empty_dict(self):
        assert HandlerConfigurator._correlate_field({}) is None


class TestProjectorSequentialBy:
    def test_projector_stores_sequential_by(self, test_domain):
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjector)
        test_domain.init(traverse=False)

        assert ProductSummaryProjector.meta_.sequential_by == "product_id"

    def test_projector_defaults_to_none_and_adds_no_partition(self, test_domain):
        _register_product(test_domain)
        test_domain.register(UnpartitionedProductSummaryProjector)
        test_domain.init(traverse=False)

        assert UnpartitionedProductSummaryProjector.meta_.sequential_by is None
        assert test_domain._partition_keys == {}

    def test_decorator_accepts_sequential_by(self, test_domain):
        """A projector takes `sequential_by` as a class keyword."""
        _register_product(test_domain)

        test_domain.register(ProductSummaryProjector)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {"test::product": "product_id"}

    def test_projector_partitions_its_events_category(self, test_domain):
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjector)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {"test::product": "product_id"}

    def test_projector_on_stream_categories_keys_off_event_category(self, test_domain):
        # The Unit of Work reads the key at commit from the category each event
        # is published to. The projector's subscribed categories carry no key.
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjectorOnStreamCategories)
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {"test::product": "product_id"}

    def test_missing_field_on_projector_raises(self, test_domain):
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjectorWithMissingField)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        message = str(exc.value)
        assert "ProductSummaryProjector" in message
        assert "Event `ProductCreated`" in message
        assert "`missing`" in message

    def test_every_handled_event_must_carry_the_field(self, test_domain):
        # Checking only the first event would let this projector through.
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjectorBySku)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "Event `ProductRetired` has no field named `sku`" in str(exc.value)

    @pytest.mark.parametrize("value", [True, False, ""])
    def test_projector_rejects_a_value_that_is_not_a_field_name(
        self, test_domain, value
    ):
        _register_product(test_domain)
        test_domain.register(_product_projector(value))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        message = str(exc.value)
        assert f"`ProductSummaryProjector` declares `sequential_by={value!r}`" in (
            message
        )
        assert "is for process managers only" in message

    def test_event_handler_rejects_the_boolean_form(self, test_domain):
        _register_product(test_domain)
        test_domain.register(_product_event_handler(True))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        assert "`ProductEventHandler` declares `sequential_by=True`" in str(exc.value)

    def test_conflicting_keys_with_event_handler_raise(self, test_domain):
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjector)
        test_domain.register(_product_event_handler("sku"))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)
        message = str(exc.value)
        assert "conflicting keys" in message
        assert "`product_id` (from `ProductSummaryProjector`)" in message
        assert "`sku` (from `ProductEventHandler`)" in message

    def test_same_key_as_event_handler_passes(self, test_domain):
        _register_product(test_domain)
        test_domain.register(ProductSummaryProjector)
        test_domain.register(_product_event_handler("product_id"))
        test_domain.init(traverse=False)

        assert test_domain._partition_keys == {"test::product": "product_id"}

    def test_validation_skips_a_wildcard_method_on_a_projector(self, test_domain):
        # ``setup_projectors`` rejects a wildcard method during ``init()``, so
        # call the validation directly to check that it skips the method
        # instead of reading event fields off the "$any" string.
        _register_product(test_domain)
        test_domain.register(WildcardProjector)

        test_domain._handler_configurator.validate_sequential_by()

        assert test_domain._partition_keys == {"test::product": "product_id"}

    def test_event_without_a_resolved_category_adds_no_key(self, test_domain):
        # Before ``init()`` resolves it, a string ``part_of`` has no stream
        # category, so no key can be recorded for the event.
        test_domain.register(LooseProductCreated)
        test_domain.register(ProductSummary)
        test_domain.register(LooseProjector)

        test_domain._handler_configurator.validate_sequential_by()

        assert test_domain._partition_keys == {}

    def test_non_partitioning_broker_rejects_projector(self):
        domain = Domain(name="CapProjector")
        try:
            _register_product(domain)
            domain.register(ProductSummaryProjector)
            with domain.domain_context():
                domain.init(traverse=False)
            domain.brokers._brokers["default"] = _StubBroker(
                "default", BrokerCapabilities.RELIABLE_MESSAGING
            )

            with pytest.raises(IncorrectUsageError) as exc:
                domain._handler_configurator.validate_sequential_by_capabilities()
            message = str(exc.value)
            assert "STREAM_PARTITIONING" in message
            assert "capprojector::product" in message
        finally:
            domain.close()
