from uuid import uuid4

import pytest
from opentelemetry import trace
from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import TraceFlags

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils.eventing import (
    Message,
    MessageHeaders,
    Metadata,
    TraceParent,
)
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from protean.utils.telemetry import (
    extract_context_from_traceparent,
    inject_traceparent_from_context,
)


class User(BaseAggregate):
    user_id = Identifier(identifier=True)
    name = String(required=True)
    email = String(required=True)


class RegisterUser(BaseCommand):
    user_id = Identifier(identifier=True)
    name = String(required=True)
    email = String(required=True)


class UserRegistered(BaseEvent):
    user_id = Identifier(identifier=True)
    name = String(required=True)
    email = String(required=True)


class UserCommandHandler(BaseCommandHandler):
    @handle(RegisterUser)
    def register(self, command: RegisterUser):
        user = User(user_id=command.user_id, name=command.name, email=command.email)
        user.raise_(
            UserRegistered(
                user_id=command.user_id,
                name=command.name,
                email=command.email,
            )
        )
        current_domain.repository_for(User).add(user)
        return {"registered": command.user_id}


class UserEventHandler(BaseEventHandler):
    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered):
        pass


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


EXTERNAL_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
EXTERNAL_SPAN_ID = "00f067aa0ba902b7"
EXTERNAL_TRACEPARENT = f"00-{EXTERNAL_TRACE_ID}-{EXTERNAL_SPAN_ID}-01"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(RegisterUser, part_of=User)
    test_domain.register(UserCommandHandler, part_of=User)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.init(traverse=False)


@pytest.fixture()
def span_exporter(test_domain):
    return _init_telemetry_in_memory(test_domain)


def _command_handler_span(span_exporter):
    return next(
        s
        for s in span_exporter.get_finished_spans()
        if s.attributes.get("protean.handler.name") == "UserCommandHandler"
    )


class TestExtractContextFromTraceparent:
    def test_returns_none_when_traceparent_is_none(self):
        assert extract_context_from_traceparent(None) is None

    @pytest.mark.parametrize("flags, sampled", [("01", True), ("00", False)])
    def test_extracts_ids_and_sampled_flag(self, flags, sampled):
        tp = TraceParent.build(f"00-{EXTERNAL_TRACE_ID}-{EXTERNAL_SPAN_ID}-{flags}")
        ctx = extract_context_from_traceparent(tp)
        assert ctx is not None

        sc = trace.get_current_span(ctx).get_span_context()
        assert f"{sc.trace_id:032x}" == EXTERNAL_TRACE_ID
        assert f"{sc.span_id:016x}" == EXTERNAL_SPAN_ID
        assert bool(sc.trace_flags & TraceFlags.SAMPLED) is sampled


class TestInjectTraceparentFromContext:
    def test_returns_none_without_active_span(self):
        # No SDK tracer provider is set up, so no span is active.
        result = inject_traceparent_from_context()
        assert result is None


class TestCommandProcessContextExtraction:
    def test_process_span_is_child_of_incoming_traceparent(
        self, test_domain, span_exporter
    ):
        tp = TraceParent.build(EXTERNAL_TRACEPARENT)
        command = RegisterUser(
            user_id=str(uuid4()),
            name="Alice",
            email="alice@example.com",
            _metadata=Metadata(headers=MessageHeaders(traceparent=tp)),
        )

        test_domain.process(command, asynchronous=False)

        spans = span_exporter.get_finished_spans()
        process_span = next(s for s in spans if s.name == "protean.command.process")

        assert f"{process_span.context.trace_id:032x}" == EXTERNAL_TRACE_ID
        assert process_span.parent is not None
        assert f"{process_span.parent.span_id:016x}" == EXTERNAL_SPAN_ID

    def test_process_span_without_traceparent_is_root(self, test_domain, span_exporter):
        command = RegisterUser(
            user_id=str(uuid4()),
            name="Bob",
            email="bob@example.com",
        )

        test_domain.process(command, asynchronous=False)

        spans = span_exporter.get_finished_spans()
        process_span = next(s for s in spans if s.name == "protean.command.process")

        assert process_span.parent is None


class TestCommandEnrichContextInjection:
    def test_enriched_command_traceparent_matches_enrich_span(
        self, test_domain, span_exporter
    ):
        uid = str(uuid4())
        command = RegisterUser(
            user_id=uid,
            name="Dave",
            email="dave@example.com",
        )

        enriched = test_domain._enrich_command(command, asynchronous=False)

        tp = enriched._metadata.headers.traceparent
        assert tp is not None

        spans = span_exporter.get_finished_spans()
        enrich_span = next(s for s in spans if s.name == "protean.command.enrich")
        assert tp.trace_id == f"{enrich_span.context.trace_id:032x}"
        assert tp.parent_id == f"{enrich_span.context.span_id:016x}"
        assert tp.sampled is True


class TestEventTraceparentInjection:
    def test_event_carries_traceparent_from_processing_span(
        self, test_domain, span_exporter
    ):
        uid = str(uuid4())
        command = RegisterUser(
            user_id=uid,
            name="Eve",
            email="eve@example.com",
        )

        test_domain.process(command, asynchronous=False)

        stream = f"{User.meta_.stream_category}-{uid}"
        events = test_domain.event_store.read(stream)

        user_registered = [
            e for e in events if e.metadata.headers.type == UserRegistered.__type__
        ]
        assert len(user_registered) == 1

        tp = user_registered[0].metadata.headers.traceparent
        handler_span = _command_handler_span(span_exporter)
        assert tp.trace_id == f"{handler_span.context.trace_id:032x}"
        assert tp.parent_id == f"{handler_span.context.span_id:016x}"


class TestRoundTripTracePropagation:
    def test_events_share_trace_id_with_new_parent_id(self, test_domain, span_exporter):
        tp = TraceParent.build(EXTERNAL_TRACEPARENT)
        uid = str(uuid4())
        command = RegisterUser(
            user_id=uid,
            name="Frank",
            email="frank@example.com",
            _metadata=Metadata(headers=MessageHeaders(traceparent=tp)),
        )

        test_domain.process(command, asynchronous=False)

        stream = f"{User.meta_.stream_category}-{uid}"
        events = test_domain.event_store.read(stream)

        user_registered = [
            e for e in events if e.metadata.headers.type == UserRegistered.__type__
        ]
        assert len(user_registered) == 1

        event_tp = user_registered[0].metadata.headers.traceparent
        handler_span = _command_handler_span(span_exporter)
        assert event_tp.trace_id == EXTERNAL_TRACE_ID
        assert event_tp.parent_id == f"{handler_span.context.span_id:016x}"

    def test_full_span_tree_connectivity(self, test_domain, span_exporter):
        tp = TraceParent.build(EXTERNAL_TRACEPARENT)
        uid = str(uuid4())
        command = RegisterUser(
            user_id=uid,
            name="Hank",
            email="hank@example.com",
            _metadata=Metadata(headers=MessageHeaders(traceparent=tp)),
        )

        test_domain.process(command, asynchronous=False)

        spans = span_exporter.get_finished_spans()
        span_map = {s.name: s for s in spans}

        for s in spans:
            assert f"{s.context.trace_id:032x}" == EXTERNAL_TRACE_ID, (
                f"Span '{s.name}' has wrong trace_id"
            )

        process_span = span_map["protean.command.process"]
        assert f"{process_span.parent.span_id:016x}" == EXTERNAL_SPAN_ID

        enrich_span = span_map["protean.command.enrich"]
        assert enrich_span.parent.span_id == process_span.context.span_id


class TestEngineHandleMessageContextExtraction:
    @pytest.fixture()
    def engine(self, test_domain, span_exporter):
        return Engine(domain=test_domain, test_mode=True)

    def _make_event_message_with_traceparent(self, test_domain):
        uid = str(uuid4())
        tp = TraceParent.build(EXTERNAL_TRACEPARENT)
        user = User(user_id=uid, name="Test", email="test@example.com")
        user.raise_(
            UserRegistered(
                user_id=uid,
                name="Test",
                email="test@example.com",
                _metadata=Metadata(
                    headers=MessageHeaders(traceparent=tp),
                ),
            )
        )
        msg = Message.from_domain_object(user._events[-1])
        return msg

    @pytest.mark.asyncio
    async def test_handle_message_span_is_child_of_incoming_traceparent(
        self, engine, test_domain, span_exporter
    ):
        msg = self._make_event_message_with_traceparent(test_domain)

        await engine.handle_message(UserEventHandler, msg)

        spans = span_exporter.get_finished_spans()
        handle_span = next(
            s for s in spans if s.name == "protean.engine.handle_message"
        )

        assert f"{handle_span.context.trace_id:032x}" == EXTERNAL_TRACE_ID
        assert handle_span.parent is not None
        assert f"{handle_span.parent.span_id:016x}" == EXTERNAL_SPAN_ID

    @pytest.mark.asyncio
    async def test_handle_message_without_traceparent_is_root(
        self, engine, test_domain, span_exporter
    ):
        uid = str(uuid4())
        user = User(user_id=uid, name="Test", email="test@example.com")
        user.raise_(UserRegistered(user_id=uid, name="Test", email="test@example.com"))
        msg = Message.from_domain_object(user._events[-1])

        await engine.handle_message(UserEventHandler, msg)

        spans = span_exporter.get_finished_spans()
        handle_span = next(
            s for s in spans if s.name == "protean.engine.handle_message"
        )

        assert handle_span.parent is None


class TestNoOpBehavior:
    def test_extract_without_otel_returns_none(self, monkeypatch):
        import protean.utils.telemetry as tel_mod

        monkeypatch.setattr(tel_mod, "_OTEL_AVAILABLE", False)
        tp = TraceParent(
            trace_id=EXTERNAL_TRACE_ID, parent_id=EXTERNAL_SPAN_ID, sampled=True
        )
        assert extract_context_from_traceparent(tp) is None

    def test_inject_without_otel_returns_none(self, monkeypatch):
        import protean.utils.telemetry as tel_mod

        monkeypatch.setattr(tel_mod, "_OTEL_AVAILABLE", False)
        assert inject_traceparent_from_context() is None
