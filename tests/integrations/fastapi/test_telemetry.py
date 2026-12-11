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

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.fields import Identifier, String
from protean.integrations.fastapi import DomainContextMiddleware, instrument_app
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Order(BaseAggregate):
    order_id = Identifier(identifier=True)
    customer_name = String(required=True)


class PlaceOrder(BaseCommand):
    order_id = Identifier(identifier=True)
    customer_name = String(required=True)


class OrderCommandHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        order = Order(order_id=command.order_id, customer_name=command.customer_name)
        current_domain.repository_for(Order).add(order)
        return {"placed": command.order_id}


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


def _find_root_http_span(spans):
    """Return the root HTTP span, skipping the child send and receive spans."""
    _http_methods = ("GET", "POST", "PUT", "PATCH", "DELETE")
    span = next(
        (s for s in spans if s.parent is None and s.name.startswith(_http_methods)),
        None,
    )
    assert span is not None, f"No root HTTP span found among: {[s.name for s in spans]}"
    return span


def _make_app(domain, *, excluded_urls=None):
    app = FastAPI()

    app.add_middleware(
        DomainContextMiddleware,
        route_domain_map={"/orders": domain},
    )

    instrument_app(app, domain, excluded_urls=excluded_urls)

    @app.post("/orders")
    def create_order():
        order_id = str(uuid4())
        current_domain.process(
            PlaceOrder(order_id=order_id, customer_name="Alice"),
            asynchronous=False,
        )
        return {"order_id": order_id}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(PlaceOrder, part_of=Order)
    test_domain.register(OrderCommandHandler, part_of=Order)
    test_domain.init(traverse=False)


@pytest.fixture()
def span_exporter(test_domain):
    return _init_telemetry_in_memory(test_domain)


class TestInstrumentApp:
    def test_returns_true_when_telemetry_enabled(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = FastAPI()
        result = instrument_app(app, test_domain)
        assert result is True

    def test_returns_false_when_telemetry_disabled(self, test_domain):
        test_domain.config["telemetry"]["enabled"] = False
        app = FastAPI()
        result = instrument_app(app, test_domain)
        assert result is False

    def test_prevents_double_instrumentation(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = FastAPI()
        assert instrument_app(app, test_domain) is True
        assert instrument_app(app, test_domain) is False

    def test_passes_excluded_urls(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain, excluded_urls="health")
        client = TestClient(app)

        client.get("/health")

        spans = span_exporter.get_finished_spans()
        http_spans = [s for s in spans if s.name.startswith("GET")]
        assert len(http_spans) == 0


class TestHttpSpans:
    def test_http_span_emitted_on_request(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain)
        client = TestClient(app)

        client.post("/orders")

        spans = span_exporter.get_finished_spans()
        # The instrumentor names the root span after the HTTP method and the route.
        root_http = _find_root_http_span(spans)
        assert root_http.name.startswith("POST")

    def test_http_span_has_route_attribute(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain)
        client = TestClient(app)

        client.post("/orders")

        spans = span_exporter.get_finished_spans()
        http_span = _find_root_http_span(spans)
        assert http_span.attributes.get("http.route") == "/orders"

    def test_http_span_has_status_code(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain)
        client = TestClient(app)

        client.post("/orders")

        spans = span_exporter.get_finished_spans()
        http_span = _find_root_http_span(spans)
        # The attribute name depends on OTEL semantic conventions version
        status = http_span.attributes.get(
            "http.status_code"
        ) or http_span.attributes.get("http.response.status_code")
        assert status == 200


class TestSpanParenting:
    def test_command_span_is_child_of_http_span(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain)
        client = TestClient(app)

        client.post("/orders")

        spans = span_exporter.get_finished_spans()
        http_span = _find_root_http_span(spans)
        command_span = next(s for s in spans if s.name == "protean.command.process")

        assert command_span.parent is not None
        assert command_span.parent.span_id == http_span.context.span_id

    def test_handler_span_shares_trace_id_with_http_span(
        self, test_domain, span_exporter
    ):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain)
        client = TestClient(app)

        client.post("/orders")

        spans = span_exporter.get_finished_spans()
        http_span = _find_root_http_span(spans)
        trace_id = http_span.context.trace_id

        for span in spans:
            assert span.context.trace_id == trace_id, (
                f"Span '{span.name}' has different trace_id"
            )

    def test_full_span_tree(self, test_domain, span_exporter):
        test_domain.config["telemetry"]["enabled"] = True
        app = _make_app(test_domain)
        client = TestClient(app)

        client.post("/orders")

        spans = span_exporter.get_finished_spans()
        span_names = {s.name for s in spans}

        assert any(n.startswith("POST") for n in span_names)
        assert "protean.command.process" in span_names
        assert "protean.handler.execute" in span_names

        command_span = next(s for s in spans if s.name == "protean.command.process")
        http_span = _find_root_http_span(spans)
        assert command_span.parent.span_id == http_span.context.span_id

        handler_span = next(s for s in spans if s.name == "protean.handler.execute")
        assert handler_span.parent.span_id == command_span.context.span_id


class TestGracefulDegradation:
    def test_no_op_when_telemetry_disabled(self, test_domain):
        test_domain.config["telemetry"]["enabled"] = False
        app = FastAPI()
        result = instrument_app(app, test_domain)
        assert result is False
        assert not getattr(app, "_is_instrumented_by_opentelemetry", False)

    def test_no_op_when_instrumentor_missing(self, test_domain, monkeypatch):
        test_domain.config["telemetry"]["enabled"] = True
        test_domain._otel_init_attempted = True

        original_import = (
            __builtins__.__import__
            if hasattr(__builtins__, "__import__")
            else __import__
        )

        def mock_import(name, *args, **kwargs):
            if "opentelemetry.instrumentation.fastapi" in name:
                raise ImportError("mocked")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr("builtins.__import__", mock_import)

        app = FastAPI()
        result = instrument_app(app, test_domain)
        assert result is False

    def test_initializes_telemetry_if_not_attempted(self, test_domain):
        test_domain.config["telemetry"]["enabled"] = True
        # Without the span_exporter fixture, ``_otel_init_attempted`` is unset, so
        # instrument_app() runs the telemetry init.
        assert not getattr(test_domain, "_otel_init_attempted", False)

        app = FastAPI()
        # The init can fail with no real exporter, and it still sets the flag.
        instrument_app(app, test_domain)
        assert getattr(test_domain, "_otel_init_attempted", False)

    def test_instruments_without_providers(self, test_domain):
        test_domain.config["telemetry"]["enabled"] = True
        test_domain._otel_init_attempted = True
        test_domain._otel_tracer_provider = None
        test_domain._otel_meter_provider = None

        app = FastAPI()
        result = instrument_app(app, test_domain)
        assert result is True
