import json
from uuid import uuid4

import pytest
from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.aggregate import apply
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.tracing import TRACE_STREAM, TraceEmitter
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Customer(Aggregate):
    customer_id = Identifier(identifier=True)
    name = String(required=True)
    email = String(required=True)


class CustomerRegistered(Event, part_of=Customer):
    customer_id = Identifier(identifier=True)
    name = String(required=True)
    email = String(required=True)


class RegisterCustomer(Command, part_of=Customer):
    customer_id = Identifier(identifier=True)
    name = String(required=True)
    email = String(required=True)


class CustomerCommandHandler(CommandHandler, part_of=Customer):
    @handle(RegisterCustomer)
    def register(self, command: RegisterCustomer):
        customer = Customer(
            customer_id=command.customer_id,
            name=command.name,
            email=command.email,
        )
        customer.raise_(
            CustomerRegistered(
                customer_id=command.customer_id,
                name=command.name,
                email=command.email,
            )
        )
        current_domain.repository_for(Customer).add(customer)
        return {"registered": command.customer_id}


class FailingRegisterCustomer(Command, part_of=Customer):
    customer_id = Identifier(identifier=True)


class FailingCustomerHandler(CommandHandler, part_of=Customer):
    @handle(FailingRegisterCustomer)
    def register(self, command: FailingRegisterCustomer):
        raise RuntimeError("registration failed")


class CustomerEventHandler(EventHandler, part_of=Customer):
    @handle(CustomerRegistered)
    def on_registered(self, event: CustomerRegistered):
        pass


class WalletCreated(Event, part_of="Wallet"):
    wallet_id = Identifier(identifier=True)
    owner = String(required=True)


class Wallet(Aggregate, event_sourced=True):
    wallet_id = Identifier(identifier=True)
    owner = String(required=True)

    @classmethod
    def create(cls, wallet_id: str, owner: str) -> "Wallet":
        wallet = cls(wallet_id=wallet_id, owner=owner)
        wallet.raise_(WalletCreated(wallet_id=wallet_id, owner=owner))
        return wallet

    @apply
    def on_wallet_created(self, event: WalletCreated) -> None:
        self.wallet_id = event.wallet_id
        self.owner = event.owner


class CreateWallet(Command, part_of=Wallet):
    wallet_id = Identifier(identifier=True)
    owner = String(required=True)


class WalletCommandHandler(CommandHandler, part_of=Wallet):
    @handle(CreateWallet)
    def create(self, command: CreateWallet):
        wallet = Wallet.create(wallet_id=command.wallet_id, owner=command.owner)
        current_domain.repository_for(Wallet).add(wallet)
        return {"created": command.wallet_id}


def _init_telemetry_in_memory(domain):
    resource = Resource.create({"service.name": domain.normalized_name})

    span_exporter = InMemorySpanExporter()
    tracer_provider = SDKTracerProvider(resource=resource)
    tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))

    metric_reader = InMemoryMetricReader()
    meter_provider = SDKMeterProvider(resource=resource, metric_readers=[metric_reader])

    domain._otel_tracer_provider = tracer_provider
    domain._otel_meter_provider = meter_provider
    domain._otel_init_attempted = True

    return span_exporter


def _make_event_message(domain) -> Message:
    uid = str(uuid4())
    customer = Customer(
        customer_id=uid,
        name="Test",
        email="test@example.com",
    )
    customer.raise_(
        CustomerRegistered(
            customer_id=uid,
            name="Test",
            email="test@example.com",
        )
    )
    return Message.from_domain_object(customer._events[-1])


def _span_by_name(spans, name):
    return next((s for s in spans if s.name == name), None)


def _spans_by_name(spans, name):
    return [s for s in spans if s.name == name]


def _label(span) -> str:
    handler = span.attributes.get("protean.handler.name")
    return f"{span.name}[{handler}]" if handler else span.name


def _parent_labels(spans) -> list[tuple[str, str | None]]:
    labels = {s.context.span_id: _label(s) for s in spans}
    return sorted(
        (_label(s), labels[s.parent.span_id] if s.parent else None) for s in spans
    )


def _attribute_keys(spans) -> dict[str, set[str]]:
    keys: dict[str, set[str]] = {}
    for span in spans:
        keys.setdefault(_label(span), set()).update(span.attributes)
    return keys


class RecordingRedis:
    """Stands in for the Redis server that TraceEmitter writes traces to."""

    def __init__(self):
        self.stream_entries = []

    def xadd(self, name, fields, **kwargs):
        self.stream_entries.append((name, fields))

    def publish(self, channel, message):
        pass

    def pubsub_numsub(self, channel):
        return []

    def traces(self):
        return [
            json.loads(fields["data"])
            for name, fields in self.stream_entries
            if name == TRACE_STREAM
        ]


def _record_traces(emitter: TraceEmitter) -> RecordingRedis:
    """Point the emitter at a recording Redis stand-in with persistence on."""
    redis = RecordingRedis()
    emitter._redis = redis
    emitter._persist = True
    emitter._initialized = True
    return redis


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Customer)
    test_domain.register(CustomerRegistered)
    test_domain.register(RegisterCustomer)
    test_domain.register(CustomerCommandHandler)
    test_domain.register(FailingRegisterCustomer)
    test_domain.register(FailingCustomerHandler)
    test_domain.register(CustomerEventHandler)
    test_domain.register(Wallet)
    test_domain.register(WalletCreated)
    test_domain.register(CreateWallet)
    test_domain.register(WalletCommandHandler)
    test_domain.init(traverse=False)


@pytest.fixture()
def span_exporter(test_domain):
    return _init_telemetry_in_memory(test_domain)


class TestCommandProcessingSpanTree:
    def test_process_is_the_root_of_the_span_tree(self, test_domain, span_exporter):
        test_domain.process(
            RegisterCustomer(customer_id=str(uuid4()), name="Ada", email="a@test.com"),
            asynchronous=False,
        )

        process = "protean.command.process"
        command_handler = "protean.handler.execute[CustomerCommandHandler]"
        event_handler = "protean.handler.execute[CustomerEventHandler]"
        assert _parent_labels(span_exporter.get_finished_spans()) == sorted(
            [
                (process, None),
                ("protean.command.enrich", process),
                ("protean.event_store.append", process),
                (command_handler, process),
                ("protean.repository.add", command_handler),
                ("protean.uow.commit", command_handler),
                ("protean.event_store.append", "protean.uow.commit"),
                (event_handler, "protean.uow.commit"),
                ("protean.uow.commit", event_handler),
            ]
        )

    def test_no_orphaned_spans(self, test_domain, span_exporter):
        test_domain.process(
            RegisterCustomer(
                customer_id=str(uuid4()), name="Grace", email="g@test.com"
            ),
            asynchronous=False,
        )

        spans = span_exporter.get_finished_spans()
        span_ids = {s.context.span_id for s in spans}
        trace_id = spans[0].context.trace_id

        for span in spans:
            assert span.context.trace_id == trace_id, (
                f"Span '{span.name}' has wrong trace_id"
            )
            if span.parent is not None:
                assert span.parent.span_id in span_ids, (
                    f"Span '{span.name}' has parent span_id not in the span tree"
                )
                assert span.parent.trace_id == trace_id, (
                    f"Span '{span.name}' parent has different trace_id"
                )


class TestComplementaryAttributes:
    def test_each_layer_carries_its_own_attributes(self, test_domain, span_exporter):
        test_domain.process(
            RegisterCustomer(customer_id=str(uuid4()), name="Lin", email="l@test.com"),
            asynchronous=False,
        )

        handler_keys = {
            "protean.handler.name",
            "protean.handler.type",
            "protean.correlation_id",
        }
        assert _attribute_keys(span_exporter.get_finished_spans()) == {
            "protean.command.process": {
                "protean.command.type",
                "protean.command.id",
                "protean.stream",
                "protean.correlation_id",
            },
            "protean.command.enrich": {"protean.command.type"},
            "protean.handler.execute[CustomerCommandHandler]": handler_keys,
            # The event handler runs with its event as the current message, and
            # the event's causation_id names the command.
            "protean.handler.execute[CustomerEventHandler]": handler_keys
            | {"protean.causation_id"},
            "protean.repository.add": {"protean.aggregate.type", "protean.provider"},
            "protean.uow.commit": {
                "protean.correlation_id",
                "protean.causation_id",
                "protean.uow.event_count",
                "protean.uow.session_count",
            },
            "protean.event_store.append": {
                "protean.event_store.stream",
                "protean.event_store.message_type",
                "protean.event_store.position",
            },
        }

    def test_only_the_event_handler_commit_names_the_command_as_its_cause(
        self, test_domain, span_exporter
    ):
        test_domain.process(
            RegisterCustomer(customer_id=str(uuid4()), name="Lin", email="l@test.com"),
            asynchronous=False,
        )

        spans = span_exporter.get_finished_spans()
        handler_span_ids = {
            _label(span): span.context.span_id
            for span in _spans_by_name(spans, "protean.handler.execute")
        }
        commits = {
            span.parent.span_id: span
            for span in _spans_by_name(spans, "protean.uow.commit")
        }
        event_commit = commits[
            handler_span_ids["protean.handler.execute[CustomerEventHandler]"]
        ]
        command_commit = commits[
            handler_span_ids["protean.handler.execute[CustomerCommandHandler]"]
        ]

        [process_span] = _spans_by_name(spans, "protean.command.process")
        command_id = process_span.attributes["protean.command.id"]
        assert command_id
        assert event_commit.attributes["protean.causation_id"] == command_id
        assert "protean.causation_id" not in command_commit.attributes

    def test_event_store_span_attributes(self, test_domain, span_exporter):
        test_domain.process(
            RegisterCustomer(customer_id=str(uuid4()), name="ES", email="e@test.com"),
            asynchronous=False,
        )

        spans = span_exporter.get_finished_spans()
        append_spans = _spans_by_name(spans, "protean.event_store.append")
        assert len(append_spans) >= 1

        for append_span in append_spans:
            assert "protean.event_store.stream" in append_span.attributes
            assert "protean.event_store.message_type" in append_span.attributes
            assert "protean.event_store.position" in append_span.attributes


class TestEngineSpanHierarchy:
    @pytest.fixture()
    def engine(self, test_domain):
        return Engine(domain=test_domain, test_mode=True)

    @pytest.mark.asyncio
    async def test_engine_handler_span_has_complementary_type(
        self, test_domain, span_exporter, engine
    ):
        message = _make_event_message(test_domain)
        await engine.handle_message(CustomerEventHandler, message)

        spans = span_exporter.get_finished_spans()
        engine_span = _span_by_name(spans, "protean.engine.handle_message")
        handler_span = _span_by_name(spans, "protean.handler.execute")

        assert "protean.subscription_type" in engine_span.attributes
        assert "protean.handler.type" in handler_span.attributes
        assert handler_span.attributes["protean.handler.type"] == "EVENT_HANDLER"

    @pytest.mark.asyncio
    async def test_engine_span_is_the_root_of_the_handler_tree(
        self, test_domain, span_exporter, engine
    ):
        await engine.handle_message(
            CustomerEventHandler, _make_event_message(test_domain)
        )

        engine_span = "protean.engine.handle_message[CustomerEventHandler]"
        handler_span = "protean.handler.execute[CustomerEventHandler]"
        spans = span_exporter.get_finished_spans()
        assert _parent_labels(spans) == sorted(
            [
                (engine_span, None),
                (handler_span, engine_span),
                ("protean.uow.commit", handler_span),
            ]
        )
        assert _attribute_keys(spans) == {
            engine_span: {
                "protean.handler.name",
                "protean.message.type",
                "protean.message.id",
                "protean.stream_category",
                "protean.subscription_type",
            },
            handler_span: {"protean.handler.name", "protean.handler.type"},
            "protean.uow.commit": {
                "protean.uow.event_count",
                "protean.uow.session_count",
            },
        }


class TestErrorSpanPropagation:
    def test_error_spans_share_trace_id(self, test_domain, span_exporter):
        with pytest.raises(RuntimeError):
            test_domain.process(
                FailingRegisterCustomer(customer_id=str(uuid4())),
                asynchronous=False,
            )

        spans = span_exporter.get_finished_spans()
        trace_ids = {s.context.trace_id for s in spans}
        assert len(trace_ids) == 1


class TestObservatoryTraceAlignment:
    def test_observatory_traces_emitted_during_sync_processing(
        self, test_domain, span_exporter
    ):
        redis = _record_traces(test_domain.trace_emitter)

        test_domain.process(
            RegisterCustomer(
                customer_id=str(uuid4()), name="Obs", email="obs@test.com"
            ),
            asynchronous=False,
        )

        span_names = {s.name for s in span_exporter.get_finished_spans()}
        assert "protean.command.process" in span_names
        assert "protean.handler.execute" in span_names

        traces = redis.traces()
        trace_events = [t["event"] for t in traces]
        assert "handler.started" in trace_events
        assert "handler.completed" in trace_events

        completed = next(
            t
            for t in traces
            if t["event"] == "handler.completed"
            and t["handler"] == "CustomerCommandHandler"
        )
        assert completed["duration_ms"] >= 0

        spans = span_exporter.get_finished_spans()
        process_span = _span_by_name(spans, "protean.command.process")
        handler_span = next(
            s
            for s in _spans_by_name(spans, "protean.handler.execute")
            if s.parent.span_id == process_span.context.span_id
        )
        assert completed["handler"] == handler_span.attributes["protean.handler.name"]
        assert completed["message_id"] == process_span.attributes["protean.command.id"]
        assert (
            completed["message_type"] == process_span.attributes["protean.command.type"]
        )

    def test_observatory_error_traces_on_failure(self, test_domain, span_exporter):
        redis = _record_traces(test_domain.trace_emitter)

        with pytest.raises(RuntimeError):
            test_domain.process(
                FailingRegisterCustomer(customer_id=str(uuid4())),
                asynchronous=False,
            )

        traces = redis.traces()
        trace_events = [t["event"] for t in traces]
        assert "handler.started" in trace_events
        assert "handler.failed" in trace_events

        failed = next(t for t in traces if t["event"] == "handler.failed")
        assert failed["status"] == "error"
        assert "registration failed" in failed["error"]


class TestEngineObservatoryTraceAlignment:
    @pytest.fixture()
    def engine(self, test_domain):
        return Engine(domain=test_domain, test_mode=True)

    @pytest.mark.asyncio
    async def test_engine_observatory_traces_match_otel_span(
        self, test_domain, span_exporter, engine
    ):
        message = _make_event_message(test_domain)
        redis = _record_traces(engine.emitter)

        await engine.handle_message(CustomerEventHandler, message)

        spans = span_exporter.get_finished_spans()
        engine_span = _span_by_name(spans, "protean.engine.handle_message")
        assert engine_span is not None

        traces = redis.traces()
        trace_events = [t["event"] for t in traces]
        assert "handler.started" in trace_events
        assert "handler.completed" in trace_events

        started = next(t for t in traces if t["event"] == "handler.started")
        completed = next(t for t in traces if t["event"] == "handler.completed")
        assert engine_span.attributes["protean.handler.name"] == completed["handler"]
        assert engine_span.attributes["protean.message.id"] == started["message_id"]


class TestOTelDisabled:
    def test_event_sourced_works(self, test_domain):
        wid = str(uuid4())
        result = test_domain.process(
            CreateWallet(wallet_id=wid, owner="NoOTel"),
            asynchronous=False,
        )
        assert result == {"created": wid}

    def test_observatory_traces_still_emit_without_otel(self, test_domain):
        redis = _record_traces(test_domain.trace_emitter)

        test_domain.process(
            RegisterCustomer(
                customer_id=str(uuid4()), name="Trace", email="t@test.com"
            ),
            asynchronous=False,
        )

        trace_events = [t["event"] for t in redis.traces()]
        assert "handler.started" in trace_events
        assert "handler.completed" in trace_events
