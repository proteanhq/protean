from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from protean import Command, CommandHandler, EventHandler, Subscriber
from protean.fields import Identifier
from protean.integrations.fastapi import DomainContextMiddleware
from protean.server import Engine
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from tests.tracing.elements import (
    ConfirmOrder,
    Order,
    OrderCommandHandler,
    OrderConfirmed,
    OrderPlaced,
    OrderPlacedAutoConfirmHandler,
    OrderShipped,
    OrderSummary,
    OrderSummaryProjector,
    PlaceOrder,
    ShipOrder,
)


def _read_events(test_domain, order_id: str) -> list[Message]:
    stream = f"{Order.meta_.stream_category}-{order_id}"
    return test_domain.event_store.read(stream)


def _read_commands(test_domain, order_id: str) -> list[Message]:
    stream = f"{Order.meta_.stream_category}:command-{order_id}"
    return test_domain.event_store.read(stream)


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
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderConfirmed)
    test_domain.register(OrderShipped)
    test_domain.register(PlaceOrder)
    test_domain.register(ConfirmOrder)
    test_domain.register(ShipOrder)
    test_domain.register(OrderCommandHandler)
    test_domain.init(traverse=False)


@pytest.fixture
def order_id() -> str:
    return str(uuid4())


@pytest.fixture
def span_exporter(test_domain):
    return _init_telemetry_in_memory(test_domain)


class TestFullChainCorrelationPropagation:
    """One PlaceOrder runs the auto-confirm chain and the OrderSummary projector.

    All messages share the same correlation_id and each event's causation_id
    points to the command that produced it.
    """

    @pytest.fixture(autouse=True)
    def register_chain_elements(self, test_domain):
        test_domain.register(OrderPlacedAutoConfirmHandler)
        test_domain.register(OrderSummary)
        test_domain.register(OrderSummaryProjector)
        test_domain.init(traverse=False)

    @pytest.mark.eventstore
    def test_all_events_share_correlation_id(self, test_domain, order_id):
        external_corr = "e2e-chain-corr-001"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=99.99),
            asynchronous=False,
            correlation_id=external_corr,
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2, (
            f"Expected OrderPlaced + OrderConfirmed, got {len(events)}"
        )

        for event_msg in events:
            assert event_msg.metadata.domain.correlation_id == external_corr

    @pytest.mark.eventstore
    def test_all_events_have_causation_ids(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=99.99),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2

        for event_msg in events:
            assert event_msg.metadata.domain.causation_id is not None

    @pytest.mark.eventstore
    def test_projection_created_from_chain(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=99.99),
            asynchronous=False,
        )

        summary = test_domain.repository_for(OrderSummary).get(order_id)
        assert summary is not None
        assert summary.customer == "Alice"
        assert summary.amount == 99.99

    @pytest.mark.eventstore
    def test_auto_correlation_id_consistent_across_chain(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=99.99),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2

        correlation_ids = {e.metadata.domain.correlation_id for e in events}
        assert len(correlation_ids) == 1
        assert None not in correlation_ids

    @pytest.mark.eventstore
    def test_event_types_in_chain(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=99.99),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2

        event_types = [m.metadata.headers.type for m in events]
        assert OrderPlaced.__type__ in event_types
        assert OrderConfirmed.__type__ in event_types

    @pytest.mark.eventstore
    def test_projection_traceable_to_original_command(self, test_domain, order_id):
        external_corr = "e2e-trace-projection"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=99.99),
            asynchronous=False,
            correlation_id=external_corr,
        )

        commands = _read_commands(test_domain, order_id)
        assert len(commands) >= 1
        assert commands[0].metadata.domain.correlation_id == external_corr

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2
        for event_msg in events:
            assert event_msg.metadata.domain.correlation_id == external_corr

        # The projection exists only when the whole chain ran.
        summary = test_domain.repository_for(OrderSummary).get(order_id)
        assert summary is not None


class TestExternalCorrelationIdViaHTTP:
    @pytest.fixture()
    def app(self, test_domain) -> FastAPI:
        app = FastAPI()
        app.add_middleware(
            DomainContextMiddleware,
            route_domain_map={"/orders": test_domain},
        )

        @app.post("/orders")
        def create_order():
            oid = str(uuid4())
            current_domain.process(
                PlaceOrder(order_id=oid, customer="Bob", amount=50.0),
                asynchronous=False,
            )
            return {"order_id": oid}

        return app

    @pytest.fixture()
    def client(self, app) -> TestClient:
        return TestClient(app)

    @pytest.mark.eventstore
    def test_header_correlation_id_on_command(self, client, test_domain):
        response = client.post(
            "/orders",
            headers={"X-Correlation-ID": "caller-provided-id"},
        )
        assert response.status_code == 200

        order_id = response.json()["order_id"]
        commands = _read_commands(test_domain, order_id)
        assert len(commands) >= 1
        assert commands[0].metadata.domain.correlation_id == "caller-provided-id"

    @pytest.mark.eventstore
    def test_header_correlation_id_on_events(self, client, test_domain):
        response = client.post(
            "/orders",
            headers={"X-Correlation-ID": "caller-provided-id"},
        )
        assert response.status_code == 200

        order_id = response.json()["order_id"]
        events = _read_events(test_domain, order_id)
        assert len(events) >= 1, "Expected at least one event"
        for event_msg in events:
            assert event_msg.metadata.domain.correlation_id == "caller-provided-id"

    def test_response_header_echoes_correlation_id(self, client):
        response = client.post(
            "/orders",
            headers={"X-Correlation-ID": "caller-provided-id"},
        )
        assert response.status_code == 200
        assert response.headers["X-Correlation-ID"] == "caller-provided-id"

    def test_auto_generated_when_no_header(self, client):
        response = client.post("/orders")
        assert response.status_code == 200
        assert "X-Correlation-ID" in response.headers
        assert len(response.headers["X-Correlation-ID"]) > 0


class _PlaceOrderSubscriber(Subscriber, stream="external_orders"):
    """Places an order from an external broker message."""

    def __call__(self, data: dict) -> None:
        payload = data.get("data", data)
        current_domain.process(
            PlaceOrder(
                order_id=payload["order_id"],
                customer=payload["customer"],
                amount=payload["amount"],
            ),
            asynchronous=False,
        )


class TestBrokerSubscriberCorrelationPropagation:
    """The inline broker carries the messages, so these tests need no Redis."""

    def _register_subscriber(self, test_domain):
        test_domain.register(_PlaceOrderSubscriber)
        test_domain.init(traverse=False)

    @pytest.mark.asyncio
    @pytest.mark.eventstore
    async def test_broker_correlation_id_flows_to_command(self, test_domain, order_id):
        self._register_subscriber(test_domain)
        engine = Engine(domain=test_domain, test_mode=True)

        message = {
            "data": {
                "order_id": order_id,
                "customer": "Charlie",
                "amount": 75.0,
            },
            "metadata": {
                "domain": {"correlation_id": "broker-corr-001"},
            },
        }

        result = await engine.handle_broker_message(
            _PlaceOrderSubscriber,
            message,
            message_id="broker-msg-100",
            stream="external_orders",
        )
        assert result is True

        commands = _read_commands(test_domain, order_id)
        assert len(commands) >= 1
        assert commands[0].metadata.domain.correlation_id == "broker-corr-001"

    @pytest.mark.asyncio
    @pytest.mark.eventstore
    async def test_broker_correlation_id_flows_to_events(self, test_domain, order_id):
        self._register_subscriber(test_domain)
        engine = Engine(domain=test_domain, test_mode=True)

        message = {
            "data": {
                "order_id": order_id,
                "customer": "Diana",
                "amount": 120.0,
            },
            "metadata": {
                "domain": {"correlation_id": "broker-corr-002"},
            },
        }

        await engine.handle_broker_message(
            _PlaceOrderSubscriber,
            message,
            message_id="broker-msg-200",
            stream="external_orders",
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 1, "Expected at least one event"
        for event_msg in events:
            assert event_msg.metadata.domain.correlation_id == "broker-corr-002"

    @pytest.mark.asyncio
    @pytest.mark.eventstore
    async def test_auto_generated_when_no_broker_correlation(
        self, test_domain, order_id
    ):
        self._register_subscriber(test_domain)
        engine = Engine(domain=test_domain, test_mode=True)

        message = {
            "order_id": order_id,
            "customer": "Eve",
            "amount": 200.0,
        }

        await engine.handle_broker_message(
            _PlaceOrderSubscriber,
            message,
            message_id="broker-msg-300",
            stream="external_orders",
        )

        commands = _read_commands(test_domain, order_id)
        assert len(commands) >= 1
        auto_corr = commands[0].metadata.domain.correlation_id
        assert auto_corr is not None
        assert len(auto_corr) > 0

        events = _read_events(test_domain, order_id)
        assert len(events) >= 1
        for event_msg in events:
            assert event_msg.metadata.domain.correlation_id == auto_corr


class TestEventHandlerCausationChain:
    @pytest.fixture(autouse=True)
    def register_event_handler(self, test_domain):
        test_domain.register(OrderPlacedAutoConfirmHandler)
        test_domain.init(traverse=False)

    @pytest.mark.eventstore
    def test_chained_command_inherits_correlation_id(self, test_domain, order_id):
        external_corr = "causation-chain-corr"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Frank", amount=150.0),
            asynchronous=False,
            correlation_id=external_corr,
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2

        for event_msg in events:
            assert event_msg.metadata.domain.correlation_id == external_corr

    @pytest.mark.eventstore
    def test_first_event_causation_points_to_command(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Frank", amount=150.0),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        assert len(commands) >= 1
        root_cmd_id = commands[0].metadata.headers.id

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2

        assert events[0].metadata.domain.causation_id == root_cmd_id

    @pytest.mark.eventstore
    def test_chained_events_causation_ids_are_not_self_referential(
        self, test_domain, order_id
    ):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Frank", amount=150.0),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        assert len(events) >= 2

        for event_msg in events:
            assert (
                event_msg.metadata.domain.causation_id != event_msg.metadata.headers.id
            )


class ConfirmOrderByReference(Command, part_of="Order"):
    """Confirms an order under a message identity distinct from the order ID."""

    confirmation_id = Identifier(identifier=True)
    order_id = Identifier(required=True)


class ConfirmOrderByReferenceHandler(CommandHandler, part_of=Order):
    @handle(ConfirmOrderByReference)
    def confirm(self, command: ConfirmOrderByReference) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.confirm()
        repo.add(order)


class OrderPlacedConfirmByReferenceHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        current_domain.process(
            ConfirmOrderByReference(
                confirmation_id=f"confirm-{event.order_id}", order_id=event.order_id
            ),
            asynchronous=False,
        )


# The event handler runs with `OrderPlaced` as the current message, so the
# chained command's causation ID is the event's ID, in sync and async processing.
class TestChainedCommandCausation:
    @pytest.fixture(autouse=True)
    def register_event_handler(self, test_domain):
        test_domain.register(ConfirmOrderByReference)
        test_domain.register(ConfirmOrderByReferenceHandler)
        test_domain.register(OrderPlacedConfirmByReferenceHandler)
        test_domain.init(traverse=False)

    @pytest.mark.eventstore
    def test_chained_event_causation_points_to_chained_command(
        self, test_domain, order_id
    ):
        """`OrderConfirmed` points to the command that produced it.

        That command, `ConfirmOrderByReference`, points to the `OrderPlaced` event
        whose handler sent it. The event points to the root `PlaceOrder`.
        """
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Frank", amount=150.0),
            asynchronous=False,
        )

        root_cmds = _read_commands(test_domain, order_id)
        assert len(root_cmds) == 1
        root_cmd = root_cmds[0]

        chained_cmds = _read_commands(test_domain, f"confirm-{order_id}")
        assert len(chained_cmds) == 1
        chained_cmd = chained_cmds[0]

        events = _read_events(test_domain, order_id)
        placed_events = [
            e for e in events if e.metadata.headers.type == OrderPlaced.__type__
        ]
        assert len(placed_events) == 1
        placed = placed_events[0]
        assert placed.metadata.domain.causation_id == root_cmd.metadata.headers.id
        assert chained_cmd.metadata.domain.causation_id == placed.metadata.headers.id
        assert (
            chained_cmd.metadata.domain.correlation_id
            == root_cmd.metadata.domain.correlation_id
        )

        confirmed_events = [
            e for e in events if e.metadata.headers.type == OrderConfirmed.__type__
        ]
        assert len(confirmed_events) == 1
        assert (
            confirmed_events[0].metadata.domain.causation_id
            == chained_cmd.metadata.headers.id
        )


class TestOtelSpanCorrelationAttributes:
    """These core tests use an in-memory OTEL exporter and need no adapter marker."""

    def test_handler_execute_span_has_correlation_id(
        self, test_domain, span_exporter, order_id
    ):
        external_corr = "otel-corr-handler"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Grace", amount=80.0),
            asynchronous=False,
            correlation_id=external_corr,
        )

        spans = span_exporter.get_finished_spans()
        handler_spans = [s for s in spans if s.name == "protean.handler.execute"]
        assert len(handler_spans) >= 1, "Expected at least one handler.execute span"

        for hs in handler_spans:
            assert hs.attributes.get("protean.correlation_id") == external_corr

    def test_uow_commit_span_has_correlation_id(
        self, test_domain, span_exporter, order_id
    ):
        external_corr = "otel-corr-uow"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Henry", amount=60.0),
            asynchronous=False,
            correlation_id=external_corr,
        )

        spans = span_exporter.get_finished_spans()
        uow_spans = [s for s in spans if s.name == "protean.uow.commit"]
        assert len(uow_spans) >= 1, "Expected at least one uow.commit span"

        uow_spans_with_corr = [
            s
            for s in uow_spans
            if s.attributes.get("protean.correlation_id") == external_corr
        ]
        assert len(uow_spans_with_corr) >= 1, (
            "Expected at least one uow.commit span with correlation_id"
        )

    def test_command_process_span_has_correlation_id(
        self, test_domain, span_exporter, order_id
    ):
        external_corr = "otel-corr-process"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Ivy", amount=45.0),
            asynchronous=False,
            correlation_id=external_corr,
        )

        spans = span_exporter.get_finished_spans()
        process_spans = [s for s in spans if s.name == "protean.command.process"]
        assert len(process_spans) >= 1, "Expected at least one command.process span"

        for ps in process_spans:
            assert ps.attributes.get("protean.correlation_id") == external_corr

    def test_all_spans_share_same_correlation_id(
        self, test_domain, span_exporter, order_id
    ):
        external_corr = "otel-corr-unified"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Jack", amount=30.0),
            asynchronous=False,
            correlation_id=external_corr,
        )

        spans = span_exporter.get_finished_spans()
        protean_spans = [s for s in spans if s.name.startswith("protean.")]
        assert len(protean_spans) >= 3, (
            f"Expected at least process + handler + uow spans, got {len(protean_spans)}"
        )

        spans_with_corr = [
            s
            for s in protean_spans
            if s.attributes.get("protean.correlation_id") is not None
        ]
        assert len(spans_with_corr) >= 3, (
            f"Expected at least 3 spans with correlation_id, got {len(spans_with_corr)}"
        )

        for s in spans_with_corr:
            assert s.attributes["protean.correlation_id"] == external_corr

    def test_handler_execute_span_has_causation_id(
        self, test_domain, span_exporter, order_id
    ):
        test_domain.register(OrderPlacedAutoConfirmHandler)
        test_domain.init(traverse=False)

        external_corr = "otel-causation-chain"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Kate", amount=110.0),
            asynchronous=False,
            correlation_id=external_corr,
        )

        spans = span_exporter.get_finished_spans()
        handler_spans = [s for s in spans if s.name == "protean.handler.execute"]
        assert len(handler_spans) >= 1

        for hs in handler_spans:
            assert hs.attributes.get("protean.correlation_id") == external_corr

        root_cmd_id = _read_commands(test_domain, order_id)[0].metadata.headers.id
        placed = [
            e
            for e in _read_events(test_domain, order_id)
            if e.metadata.headers.type == OrderPlaced.__type__
        ]
        assert len(placed) == 1
        placed_id = placed[0].metadata.headers.id

        # The root PlaceOrder span has no causation ID. The event handler span
        # carries the event's causation, the root command. The span for the
        # chained ConfirmOrder names the event as its cause. Spans finish
        # innermost first.
        causations = [
            (
                hs.attributes["protean.handler.name"],
                hs.attributes["protean.causation_id"],
            )
            for hs in handler_spans
            if "protean.causation_id" in hs.attributes
        ]
        assert causations == [
            ("OrderCommandHandler", placed_id),
            ("OrderPlacedAutoConfirmHandler", root_cmd_id),
        ]

    def test_auto_generated_correlation_id_on_spans(
        self, test_domain, span_exporter, order_id
    ):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Leo", amount=25.0),
            asynchronous=False,
        )

        spans = span_exporter.get_finished_spans()
        spans_with_corr = [
            s
            for s in spans
            if s.name.startswith("protean.")
            and s.attributes.get("protean.correlation_id") is not None
        ]
        assert len(spans_with_corr) >= 3

        corr_ids = {s.attributes["protean.correlation_id"] for s in spans_with_corr}
        assert len(corr_ids) == 1
        assert None not in corr_ids
