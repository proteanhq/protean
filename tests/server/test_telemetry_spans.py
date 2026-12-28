from datetime import UTC, datetime
from uuid import uuid4

import pytest
from opentelemetry import trace
from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    Projection,
    Query,
    QueryHandler,
)
from protean.core.aggregate import apply
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, Identifier, String
from protean.utils.eventing import Message
from protean.utils.globals import current_domain, g
from protean.utils.mixins import handle, read


class Account(Aggregate):
    account_id = Identifier(identifier=True)
    name = String(required=True)


class OpenAccount(Command, part_of=Account):
    account_id = Identifier(identifier=True)
    name = String(required=True)


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open(self, command: OpenAccount):
        account = Account(account_id=command.account_id, name=command.name)
        current_domain.repository_for(Account).add(account)
        return {"opened": command.account_id}


class FailingCommand(Command, part_of=Account):
    account_id = Identifier(identifier=True)


failing_handler_span_recording: list[bool] = []


class FailingCommandHandler(CommandHandler, part_of=Account):
    @handle(FailingCommand)
    def fail(self, command: FailingCommand):
        failing_handler_span_recording.append(trace.get_current_span().is_recording())
        raise RuntimeError("handler exploded")


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)
    total_amount = Float()


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id = Identifier(required=True)


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query: GetOrdersByCustomer):
        return [
            {
                "order_id": "order-1",
                "customer_id": query.customer_id,
                "status": "shipped",
            },
            {
                "order_id": "order-2",
                "customer_id": query.customer_id,
                "status": "pending",
            },
        ]


class WalletOpened(Event, part_of="Wallet"):
    wallet_id = Identifier(identifier=True)
    owner = String(required=True)


class Wallet(Aggregate, event_sourced=True):
    wallet_id = Identifier(identifier=True)
    owner = String(required=True)

    @classmethod
    def open(cls, wallet_id: str, owner: str) -> "Wallet":
        wallet = cls(wallet_id=wallet_id, owner=owner)
        wallet.raise_(WalletOpened(wallet_id=wallet_id, owner=owner))
        return wallet

    @apply
    def on_wallet_opened(self, event: WalletOpened) -> None:
        self.wallet_id = event.wallet_id
        self.owner = event.owner


class OpenWallet(Command, part_of=Wallet):
    wallet_id = Identifier(identifier=True)
    owner = String(required=True)


class WalletCommandHandler(CommandHandler, part_of=Wallet):
    @handle(OpenWallet)
    def open_wallet(self, command: OpenWallet):
        wallet = Wallet.open(wallet_id=command.wallet_id, owner=command.owner)
        current_domain.repository_for(Wallet).add(wallet)
        return {"opened": command.wallet_id}


class AccountOpened(Event, part_of="AccountWithEvent"):
    account_id = Identifier(identifier=True)
    name = String(required=True)


class AccountWithEvent(Aggregate):
    account_id = Identifier(identifier=True)
    name = String(required=True)


class OpenAccountWithEvent(Command, part_of=AccountWithEvent):
    account_id = Identifier(identifier=True)
    name = String(required=True)


class AccountWithEventHandler(CommandHandler, part_of=AccountWithEvent):
    @handle(OpenAccountWithEvent)
    def open(self, command: OpenAccountWithEvent):
        acct = AccountWithEvent(account_id=command.account_id, name=command.name)
        acct.raise_(AccountOpened(account_id=command.account_id, name=command.name))
        current_domain.repository_for(AccountWithEvent).add(acct)
        return {"opened": command.account_id}


def _init_telemetry_in_memory(domain):
    service_name = domain.normalized_name
    resource = Resource.create({"service.name": service_name})

    span_exporter = InMemorySpanExporter()
    tracer_provider = SDKTracerProvider(resource=resource)
    tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))

    metric_reader = InMemoryMetricReader()
    meter_provider = SDKMeterProvider(resource=resource, metric_readers=[metric_reader])

    domain._otel_tracer_provider = tracer_provider
    domain._otel_meter_provider = meter_provider
    domain._otel_init_attempted = True

    return span_exporter


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Account)
    test_domain.register(OpenAccount)
    test_domain.register(AccountCommandHandler)
    test_domain.register(FailingCommand)
    test_domain.register(FailingCommandHandler)
    test_domain.register(OrderSummary)
    test_domain.register(GetOrdersByCustomer)
    test_domain.register(OrderSummaryQueryHandler)
    test_domain.register(Wallet)
    test_domain.register(WalletOpened)
    test_domain.register(OpenWallet)
    test_domain.register(WalletCommandHandler)
    test_domain.register(AccountWithEvent)
    test_domain.register(AccountOpened)
    test_domain.register(OpenAccountWithEvent)
    test_domain.register(AccountWithEventHandler)
    test_domain.init(traverse=False)


@pytest.fixture()
def span_exporter(test_domain):
    return _init_telemetry_in_memory(test_domain)


def _process_open_account(domain, **kwargs):
    domain.process(
        OpenAccount(account_id=str(uuid4()), name="Acme"),
        asynchronous=False,
        **kwargs,
    )


def _span(spans, name):
    return next(s for s in spans if s.name == name)


def _parent_names(spans) -> list[tuple[str, str | None]]:
    names = {s.context.span_id: s.name for s in spans}
    return sorted(
        (s.name, names[s.parent.span_id] if s.parent else None) for s in spans
    )


class TestCommandProcessSpan:
    def test_process_span_carries_command_attributes(self, test_domain, span_exporter):
        acct_id = str(uuid4())
        test_domain.process(
            OpenAccount(account_id=acct_id, name="Acme"),
            asynchronous=False,
        )

        process_span = _span(
            span_exporter.get_finished_spans(), "protean.command.process"
        )
        assert process_span.attributes["protean.command.type"] == OpenAccount.__type__
        stored = test_domain.event_store.read_last_message(
            f"{Account.meta_.stream_category}:command-{acct_id}"
        )
        assert stored is not None
        assert (
            process_span.attributes["protean.command.id"] == stored.metadata.headers.id
        )
        assert process_span.attributes["protean.command.id"] != acct_id
        assert process_span.attributes["protean.stream"] != ""
        assert process_span.attributes["protean.correlation_id"] != ""


class TestCommandEnrichSpan:
    def test_enrich_span_is_child_of_process_with_command_type(
        self, test_domain, span_exporter
    ):
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        process_span = _span(spans, "protean.command.process")
        enrich_span = _span(spans, "protean.command.enrich")

        assert enrich_span.parent is not None
        assert enrich_span.parent.span_id == process_span.context.span_id
        assert enrich_span.attributes["protean.command.type"] == OpenAccount.__type__

    def test_enrichers_run_inside_the_enrich_span(self, test_domain, span_exporter):
        seen_span_names = []

        def record_current_span(command):
            seen_span_names.append(trace.get_current_span().name)
            return {}

        test_domain.register_command_enricher(record_current_span)

        _process_open_account(test_domain)

        assert seen_span_names == ["protean.command.enrich"]


class _DictIdempotencyStore:
    """An idempotency store kept in a dict, with the Redis store's outcomes."""

    def __init__(self) -> None:
        self.entries: dict[str, dict] = {}

    @property
    def is_active(self) -> bool:
        return True

    def check(self, idempotency_key: str) -> dict | None:
        return self.entries.get(idempotency_key)

    def record_success(self, idempotency_key: str, result: object) -> None:
        self.entries[idempotency_key] = {"status": "success", "result": result}

    def record_error(self, idempotency_key: str, error: str) -> None:
        self.entries[idempotency_key] = {"status": "error", "error": error}


class TestCommandProcessSpanScope:
    # The checks that end ``process`` early still run inside its span.

    def test_unregistered_command_is_rejected_inside_the_process_span(self):
        other_domain = Domain(name="Other")
        other_domain.init(traverse=False)
        other_exporter = _init_telemetry_in_memory(other_domain)
        command = OpenAccount(account_id=str(uuid4()), name="Acme")

        with other_domain.domain_context():
            with pytest.raises(IncorrectUsageError, match="not registered"):
                other_domain.process(command, asynchronous=False)

        process_spans = [
            s
            for s in other_exporter.get_finished_spans()
            if s.name == "protean.command.process"
        ]
        assert len(process_spans) == 1
        assert process_spans[0].attributes["protean.command.type"] == (
            OpenAccount.__type__
        )

    def test_duplicate_idempotency_key_is_answered_inside_a_process_span(
        self, test_domain, span_exporter, monkeypatch
    ):
        monkeypatch.setattr(test_domain, "_idempotency_store", _DictIdempotencyStore())
        account_id = str(uuid4())

        first = test_domain.process(
            OpenAccount(account_id=account_id, name="Acme"),
            asynchronous=False,
            idempotency_key="open-once",
        )
        span_exporter.clear()
        second = test_domain.process(
            OpenAccount(account_id=account_id, name="Acme"),
            asynchronous=False,
            idempotency_key="open-once",
        )

        assert second == first == {"opened": account_id}
        span_names = [s.name for s in span_exporter.get_finished_spans()]
        assert span_names == ["protean.command.process"]


class TestHandlerExecuteSpan:
    def test_handler_span_is_child_of_process_with_handler_attributes(
        self, test_domain, span_exporter
    ):
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        process_span = _span(spans, "protean.command.process")
        handler_span = _span(spans, "protean.handler.execute")

        assert (
            handler_span.attributes["protean.handler.name"] == "AccountCommandHandler"
        )
        assert handler_span.attributes["protean.handler.type"] == "COMMAND_HANDLER"
        assert handler_span.parent is not None
        assert handler_span.parent.span_id == process_span.context.span_id


class TestErrorSpans:
    @pytest.mark.parametrize(
        "span_name", ["protean.command.process", "protean.handler.execute"]
    )
    def test_error_and_exception_event_recorded_on_span(
        self, test_domain, span_exporter, span_name
    ):
        with pytest.raises(RuntimeError, match="handler exploded"):
            test_domain.process(
                FailingCommand(account_id=str(uuid4())),
                asynchronous=False,
            )

        span = _span(span_exporter.get_finished_spans(), span_name)

        assert span.status.status_code == StatusCode.ERROR
        assert "handler exploded" in span.status.description
        # OTEL records exceptions as span events
        exception_events = [e for e in span.events if e.name == "exception"]
        assert len(exception_events) == 1
        assert "handler exploded" in exception_events[0].attributes["exception.message"]


class TestQueryDispatchSpan:
    def test_query_dispatch_span_wraps_query_handler_span(
        self, test_domain, span_exporter
    ):
        test_domain.dispatch(GetOrdersByCustomer(customer_id="cust-42"))

        spans = span_exporter.get_finished_spans()
        query_span = _span(spans, "protean.query.dispatch")
        handler_span = _span(spans, "protean.handler.execute")

        assert (
            query_span.attributes["protean.query.type"] == GetOrdersByCustomer.__type__
        )
        assert (
            query_span.attributes["protean.handler.name"] == "OrderSummaryQueryHandler"
        )
        assert handler_span.attributes["protean.handler.type"] == "QUERY_HANDLER"
        assert handler_span.parent is not None
        assert handler_span.parent.span_id == query_span.context.span_id


class TestNoOpWhenDisabled:
    def test_failing_handler_propagates_without_telemetry(self, test_domain):
        failing_handler_span_recording.clear()

        with pytest.raises(RuntimeError, match="handler exploded"):
            test_domain.process(
                FailingCommand(account_id=str(uuid4())),
                asynchronous=False,
            )

        assert failing_handler_span_recording == [False]


class TestUoWCommitSpan:
    def test_uow_commit_span_has_counts_and_shares_handler_trace(
        self, test_domain, span_exporter
    ):
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        handler_span = _span(spans, "protean.handler.execute")
        uow_span = _span(spans, "protean.uow.commit")

        assert uow_span.attributes["protean.uow.event_count"] >= 0
        assert uow_span.attributes["protean.uow.session_count"] >= 0
        assert uow_span.parent.span_id == handler_span.context.span_id


class TestUoWCommitSpanOnError:
    def test_uow_commit_span_records_error_on_failure(
        self, test_domain, span_exporter, monkeypatch
    ):
        store = test_domain.event_store._adapter
        original_write = store.write_message
        call_count = 0

        def _exploding_write(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            # Let command append succeed (call 1), fail on event append (call 2+)
            if call_count > 1:
                raise RuntimeError("event store exploded")
            return original_write(*args, **kwargs)

        monkeypatch.setattr(store, "write_message", _exploding_write)

        with pytest.raises(Exception):
            test_domain.process(
                OpenAccountWithEvent(account_id=str(uuid4()), name="Acme"),
                asynchronous=False,
            )

        spans = span_exporter.get_finished_spans()
        uow_spans = [s for s in spans if s.name == "protean.uow.commit"]
        assert len(uow_spans) >= 1

        # The in-memory adapter can add an earlier UoW commit span.
        error_spans = [s for s in uow_spans if s.status.status_code == StatusCode.ERROR]
        assert len(error_spans) == 1

        uow_span = error_spans[0]
        assert len(uow_span.events) > 0
        exception_event = next(e for e in uow_span.events if e.name == "exception")
        assert "event store exploded" in exception_event.attributes["exception.message"]


class TestRepositoryAddSpan:
    def test_repository_add_span_is_child_of_handler(self, test_domain, span_exporter):
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        handler_span = _span(spans, "protean.handler.execute")
        account_add = next(
            s
            for s in spans
            if s.name == "protean.repository.add"
            and s.attributes.get("protean.aggregate.type") == "Account"
        )

        assert "protean.provider" in account_add.attributes
        assert account_add.parent is not None
        assert account_add.parent.span_id == handler_span.context.span_id


class TestRepositoryGetSpan:
    def test_repository_get_span_has_aggregate_type_and_provider(
        self, test_domain, span_exporter
    ):
        acct_id = str(uuid4())
        test_domain.process(
            OpenAccount(account_id=acct_id, name="Acme"),
            asynchronous=False,
        )
        span_exporter.clear()

        test_domain.repository_for(Account).get(acct_id)

        get_span = _span(span_exporter.get_finished_spans(), "protean.repository.get")
        assert get_span.attributes["protean.aggregate.type"] == "Account"
        assert "protean.provider" in get_span.attributes


class TestEventStoreAppendSpan:
    def test_event_store_append_span_attributes_and_trace(
        self, test_domain, span_exporter
    ):
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        process_span = _span(spans, "protean.command.process")
        append_span = _span(spans, "protean.event_store.append")

        assert append_span.attributes["protean.event_store.stream"] != ""
        assert "protean.event_store.message_type" in append_span.attributes
        assert "protean.event_store.position" in append_span.attributes
        assert append_span.parent.span_id == process_span.context.span_id


class TestSpanTree:
    def test_full_span_tree_with_infrastructure(self, test_domain, span_exporter):
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        span_names = {s.name for s in spans}

        assert {
            "protean.command.process",
            "protean.command.enrich",
            "protean.handler.execute",
            "protean.repository.add",
            "protean.uow.commit",
            "protean.event_store.append",
        } <= span_names

        assert len({s.context.trace_id for s in spans}) == 1
        assert _parent_names(spans) == [
            ("protean.command.enrich", "protean.command.process"),
            ("protean.command.process", None),
            ("protean.event_store.append", "protean.command.process"),
            ("protean.handler.execute", "protean.command.process"),
            ("protean.repository.add", "protean.handler.execute"),
            ("protean.uow.commit", "protean.handler.execute"),
        ]

    def test_es_full_span_tree(self, test_domain, span_exporter):
        test_domain.process(
            OpenWallet(wallet_id=str(uuid4()), owner="Alice"),
            asynchronous=False,
        )

        spans = span_exporter.get_finished_spans()
        span_names = {s.name for s in spans}

        assert {
            "protean.command.process",
            "protean.handler.execute",
            "protean.repository.add",
            "protean.uow.commit",
            "protean.event_store.append",
        } <= span_names
        assert len({s.context.trace_id for s in spans}) == 1
        assert _parent_names(spans) == [
            ("protean.command.enrich", "protean.command.process"),
            ("protean.command.process", None),
            ("protean.event_store.append", "protean.command.process"),
            ("protean.event_store.append", "protean.uow.commit"),
            ("protean.handler.execute", "protean.command.process"),
            ("protean.repository.add", "protean.handler.execute"),
            ("protean.uow.commit", "protean.handler.execute"),
        ]


def _event_sourced_span(spans, name):
    return next(
        s
        for s in spans
        if s.name == name
        and s.attributes.get("protean.repository.kind") == "event_sourced"
    )


def _event_store_adapter_name(domain) -> str:
    return type(domain.event_store._adapter).__name__


class TestEventSourcedRepositoryAddSpan:
    def test_es_repository_add_span_attributes(self, test_domain, span_exporter):
        test_domain.process(
            OpenWallet(wallet_id=str(uuid4()), owner="Alice"),
            asynchronous=False,
        )

        add_span = _event_sourced_span(
            span_exporter.get_finished_spans(), "protean.repository.add"
        )
        assert add_span.attributes["protean.aggregate.type"] == "Wallet"
        assert add_span.attributes["protean.provider"] == _event_store_adapter_name(
            test_domain
        )


class TestEventSourcedRepositoryGetSpan:
    def test_es_repository_get_span_attributes(self, test_domain, span_exporter):
        wallet_id = str(uuid4())
        test_domain.process(
            OpenWallet(wallet_id=wallet_id, owner="Alice"),
            asynchronous=False,
        )
        span_exporter.clear()

        test_domain.repository_for(Wallet).get(wallet_id)

        get_span = _event_sourced_span(
            span_exporter.get_finished_spans(), "protean.repository.get"
        )
        assert get_span.attributes["protean.aggregate.type"] == "Wallet"
        assert get_span.attributes["protean.provider"] == _event_store_adapter_name(
            test_domain
        )


class TestEventSourcedRepositoryGetOrNoneSpan:
    def test_hit_emits_one_span_and_no_get_span(self, test_domain, span_exporter):
        wallet_id = str(uuid4())
        test_domain.process(
            OpenWallet(wallet_id=wallet_id, owner="Alice"),
            asynchronous=False,
        )
        span_exporter.clear()

        wallet = test_domain.repository_for(Wallet).get_or_none(wallet_id)
        assert wallet is not None

        spans = span_exporter.get_finished_spans()
        get_or_none_spans = [
            s for s in spans if s.name == "protean.repository.get_or_none"
        ]
        assert len(get_or_none_spans) == 1
        span = get_or_none_spans[0]
        assert span.attributes["protean.repository.kind"] == "event_sourced"
        assert span.attributes["protean.aggregate.type"] == "Wallet"
        assert span.attributes["protean.provider"] == _event_store_adapter_name(
            test_domain
        )
        assert not [s for s in spans if s.name == "protean.repository.get"]

    def test_miss_does_not_mark_span_as_error(self, test_domain, span_exporter):
        span_exporter.clear()

        assert test_domain.repository_for(Wallet).get_or_none("missing") is None

        spans = span_exporter.get_finished_spans()
        get_or_none_spans = [
            s for s in spans if s.name == "protean.repository.get_or_none"
        ]
        assert len(get_or_none_spans) == 1
        assert get_or_none_spans[0].status.status_code == StatusCode.UNSET
        assert get_or_none_spans[0].events == ()

    def test_propagated_error_marks_span_as_error(self, test_domain, span_exporter):
        span_exporter.clear()

        with pytest.raises(IncorrectUsageError):
            test_domain.repository_for(Wallet).get_or_none(
                "missing", at_version=0, as_of=datetime.now(UTC)
            )

        spans = span_exporter.get_finished_spans()
        get_or_none_spans = [
            s for s in spans if s.name == "protean.repository.get_or_none"
        ]
        assert len(get_or_none_spans) == 1
        assert get_or_none_spans[0].status.status_code == StatusCode.ERROR


def _correlated_uow_span(spans):
    """Return the first UoW commit span that carries ``protean.correlation_id``.

    Command processing can record more than one UoW commit span. One span records the
    command append. Another records the handler's changes. The handler-level commit
    runs while ``g.message_in_context`` is set. That commit carries the correlation ID.
    """
    correlated = [
        s
        for s in spans
        if s.name == "protean.uow.commit" and "protean.correlation_id" in s.attributes
    ]
    assert len(correlated) >= 1, (
        "Expected at least one UoW commit span with protean.correlation_id"
    )
    return correlated[0]


class TestSpanCorrelationAttributes:
    def test_explicit_correlation_id_on_handler_and_uow_spans(
        self, test_domain, span_exporter
    ):
        corr_id = "test-corr-123"
        _process_open_account(test_domain, correlation_id=corr_id)

        spans = span_exporter.get_finished_spans()
        handler_span = _span(spans, "protean.handler.execute")
        assert handler_span.attributes["protean.correlation_id"] == corr_id
        assert _correlated_uow_span(spans).attributes["protean.correlation_id"] == (
            corr_id
        )

    def test_root_command_spans_share_generated_correlation_and_omit_causation(
        self, test_domain, span_exporter
    ):
        # A root command has no causation chain, so no span carries a causation ID.
        _process_open_account(test_domain)

        spans = span_exporter.get_finished_spans()
        process_corr = _span(spans, "protean.command.process").attributes[
            "protean.correlation_id"
        ]
        for span in (
            _span(spans, "protean.handler.execute"),
            _correlated_uow_span(spans),
        ):
            assert span.attributes["protean.correlation_id"] != ""
            assert span.attributes["protean.correlation_id"] == process_corr
            assert "protean.causation_id" not in span.attributes

    def test_causation_id_from_parent_message_context(self, test_domain, span_exporter):
        # The engine sets ``g.message_in_context`` around an event handler call. The
        # test sets it the same way, as if an event handler dispatched the command.
        wallet = Wallet.open(wallet_id=str(uuid4()), owner="Alice")
        parent = Message.from_domain_object(wallet._events[0])
        parent_msg_id = parent.metadata.headers.id

        g.message_in_context = parent
        try:
            _process_open_account(test_domain)
        finally:
            g.pop("message_in_context", None)

        spans = span_exporter.get_finished_spans()
        handler_span = _span(spans, "protean.handler.execute")
        assert handler_span.attributes["protean.causation_id"] == parent_msg_id
        # The handler-level UoW runs while g.message_in_context has the enriched
        # command (which inherits causation_id from the parent context).
        causation_spans = [
            s
            for s in spans
            if s.name == "protean.uow.commit" and "protean.causation_id" in s.attributes
        ]
        assert len(causation_spans) >= 1
        assert causation_spans[0].attributes["protean.causation_id"] == parent_msg_id
