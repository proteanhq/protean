import logging
from unittest.mock import patch

import pytest
from opentelemetry import trace as otel_trace
from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
from opentelemetry.sdk.metrics.export import (
    InMemoryMetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from protean.utils.telemetry import (
    _DESCRIBE_MAX_LENGTH,
    _NoOpMeter,
    _NoOpTracer,
    describe_exception,
    get_meter,
    get_tracer,
    init_telemetry,
    set_span_error,
    shutdown_telemetry,
)


@pytest.fixture(autouse=True)
def _reset_otel_globals():
    """Reset the OpenTelemetry global providers after each test.

    OpenTelemetry usually lets a process set each global provider once, so the
    fixture resets its internal attributes.
    """
    yield
    # The internal attributes vary across OpenTelemetry versions, so the fixture
    # checks for each set-once guard before it resets the guard.
    if hasattr(otel_trace, "_TRACER_PROVIDER_SET_ONCE"):
        otel_trace._TRACER_PROVIDER_SET_ONCE._done = False  # type: ignore[attr-defined]
    otel_trace._TRACER_PROVIDER = None  # type: ignore[attr-defined]

    from opentelemetry.metrics import _internal as metrics_internal

    if hasattr(metrics_internal, "_METER_PROVIDER_SET_ONCE"):
        metrics_internal._METER_PROVIDER_SET_ONCE._done = False  # type: ignore[attr-defined]
    metrics_internal._METER_PROVIDER = None  # type: ignore[attr-defined]


def _enable_telemetry(domain, **overrides):
    telemetry_config = {"enabled": True, **overrides}
    domain.config["telemetry"] = {
        **domain.config.get("telemetry", {}),
        **telemetry_config,
    }


def _init_with_in_memory(domain):
    """Set up in-memory telemetry outside the OpenTelemetry globals.

    It stores the providers in the domain attributes that ``init_telemetry`` sets.
    """
    from opentelemetry.sdk.resources import Resource

    service_name = (
        domain.config.get("telemetry", {}).get("service_name") or domain.normalized_name
    )
    resource = Resource.create({"service.name": service_name})

    span_exporter = InMemorySpanExporter()
    tracer_provider = SDKTracerProvider(resource=resource)
    tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))

    metric_reader = InMemoryMetricReader()
    meter_provider = SDKMeterProvider(resource=resource, metric_readers=[metric_reader])

    domain._otel_tracer_provider = tracer_provider
    domain._otel_meter_provider = meter_provider
    domain._otel_init_attempted = True

    return tracer_provider, span_exporter, metric_reader


class TestTelemetryDisabled:
    def test_init_returns_none_when_disabled(self, test_domain):
        result = init_telemetry(test_domain)
        assert result is None

    def test_get_tracer_returns_object_when_disabled(self, test_domain):
        tracer = get_tracer(test_domain)
        assert tracer is not None

    def test_get_meter_returns_object_when_disabled(self, test_domain):
        meter = get_meter(test_domain)
        assert meter is not None

    def test_shutdown_is_safe_when_never_initialized(self, test_domain):
        shutdown_telemetry(test_domain)

    def test_default_config_has_telemetry_disabled(self, test_domain):
        telemetry_config = test_domain.config.get("telemetry", {})
        assert telemetry_config.get("enabled") is False


class TestTelemetryEnabled:
    def test_init_creates_tracer_provider(self, test_domain):
        _enable_telemetry(test_domain)
        tracer_provider, _, _ = _init_with_in_memory(test_domain)

        assert isinstance(tracer_provider, SDKTracerProvider)
        assert test_domain._otel_tracer_provider is tracer_provider

    def test_init_creates_meter_provider(self, test_domain):
        _enable_telemetry(test_domain)
        _init_with_in_memory(test_domain)

        assert isinstance(test_domain._otel_meter_provider, SDKMeterProvider)

    def test_get_tracer_returns_functional_tracer(self, test_domain):
        _enable_telemetry(test_domain)
        _, span_exporter, _ = _init_with_in_memory(test_domain)

        tracer = get_tracer(test_domain)
        with tracer.start_as_current_span("test-span") as span:
            span.set_attribute("test.key", "test-value")

        spans = span_exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == "test-span"
        assert spans[0].attributes["test.key"] == "test-value"

    def test_get_meter_returns_functional_meter(self, test_domain):
        _enable_telemetry(test_domain)
        _, _, metric_reader = _init_with_in_memory(test_domain)

        meter = get_meter(test_domain)
        counter = meter.create_counter("test.counter", description="A test counter")
        counter.add(42, {"env": "test"})

        metrics_data = metric_reader.get_metrics_data()
        assert metrics_data is not None
        resource_metrics = metrics_data.resource_metrics
        assert len(resource_metrics) > 0

    def test_shutdown_clears_providers(self, test_domain):
        _enable_telemetry(test_domain)
        _init_with_in_memory(test_domain)

        assert test_domain._otel_tracer_provider is not None
        assert test_domain._otel_meter_provider is not None

        shutdown_telemetry(test_domain)

        assert test_domain._otel_tracer_provider is None
        assert test_domain._otel_meter_provider is None

    def test_shutdown_is_idempotent(self, test_domain):
        _enable_telemetry(test_domain)
        _init_with_in_memory(test_domain)

        shutdown_telemetry(test_domain)
        shutdown_telemetry(test_domain)


class TestTelemetryConfig:
    def test_default_exporter_is_otlp(self, test_domain):
        telemetry_config = test_domain.config.get("telemetry", {})
        assert telemetry_config.get("exporter") == "otlp"

    def test_default_service_name_is_none(self, test_domain):
        telemetry_config = test_domain.config.get("telemetry", {})
        assert telemetry_config.get("service_name") is None

    def test_service_name_defaults_to_domain_name(self, test_domain):
        _enable_telemetry(test_domain)
        _, span_exporter, _ = _init_with_in_memory(test_domain)

        tracer = get_tracer(test_domain)
        with tracer.start_as_current_span("check-resource"):
            pass

        spans = span_exporter.get_finished_spans()
        assert len(spans) == 1
        resource_attrs = dict(spans[0].resource.attributes)
        assert resource_attrs["service.name"] == test_domain.normalized_name

    def test_custom_service_name(self, test_domain):
        _enable_telemetry(test_domain, service_name="my-custom-service")
        _, span_exporter, _ = _init_with_in_memory(test_domain)

        tracer = get_tracer(test_domain)
        with tracer.start_as_current_span("check-resource"):
            pass

        spans = span_exporter.get_finished_spans()
        resource_attrs = dict(spans[0].resource.attributes)
        assert resource_attrs["service.name"] == "my-custom-service"

    def test_custom_resource_attributes(self, test_domain):
        _enable_telemetry(
            test_domain,
            resource_attributes={"deployment.environment": "staging"},
        )

        from opentelemetry.sdk.resources import Resource

        config = test_domain.config.get("telemetry", {})
        resource_attrs = {"service.name": test_domain.normalized_name}
        resource_attrs.update(config.get("resource_attributes", {}))
        resource = Resource.create(resource_attrs)

        attrs = dict(resource.attributes)
        assert attrs["deployment.environment"] == "staging"

    def test_endpoint_defaults_to_none(self, test_domain):
        telemetry_config = test_domain.config.get("telemetry", {})
        assert telemetry_config.get("endpoint") is None

    def test_resource_attributes_defaults_to_empty(self, test_domain):
        telemetry_config = test_domain.config.get("telemetry", {})
        assert telemetry_config.get("resource_attributes") == {}


class TestDomainIntegration:
    def test_domain_tracer_property_returns_tracer(self, test_domain):
        _enable_telemetry(test_domain)
        _init_with_in_memory(test_domain)

        tracer = test_domain.tracer
        assert tracer is not None

    def test_domain_meter_property_returns_meter(self, test_domain):
        _enable_telemetry(test_domain)
        _init_with_in_memory(test_domain)

        meter = test_domain.meter
        assert meter is not None

    def test_domain_tracer_property_noop_when_disabled(self, test_domain):
        # Telemetry is off by default.
        tracer = test_domain.tracer
        assert tracer is not None
        with tracer.start_as_current_span("noop-span"):
            pass

    def test_domain_meter_property_noop_when_disabled(self, test_domain):
        meter = test_domain.meter
        assert meter is not None
        counter = meter.create_counter("noop.counter")
        counter.add(1)

    def test_init_attempted_only_once(self, test_domain):
        _ = test_domain.tracer
        assert test_domain._otel_init_attempted is True

        with patch("protean.utils.telemetry.init_telemetry") as mock_init:
            _ = test_domain.tracer
            _ = test_domain.meter
            mock_init.assert_not_called()


class TestNoOpFallbacks:
    def test_noop_tracer_start_span(self):
        tracer = _NoOpTracer()
        span = tracer.start_span("test")
        assert span.is_recording is False
        span.set_attribute("key", "value")
        span.end()

    def test_noop_tracer_context_manager(self):
        tracer = _NoOpTracer()
        with tracer.start_as_current_span("test") as span:
            span.set_attribute("key", "value")
            span.set_status("OK")
            span.record_exception(ValueError("test"))

    def test_noop_meter_counter(self):
        meter = _NoOpMeter()
        counter = meter.create_counter("test.counter")
        counter.add(1)
        counter.add(5, {"env": "test"})

    def test_noop_meter_histogram(self):
        meter = _NoOpMeter()
        histogram = meter.create_histogram("test.histogram")
        histogram.record(100)
        histogram.record(200, {"env": "test"})

    def test_noop_meter_up_down_counter(self):
        meter = _NoOpMeter()
        counter = meter.create_up_down_counter("test.gauge")
        counter.add(1)
        counter.add(-1)


class TestOtelNotInstalled:
    def test_get_tracer_returns_noop_when_otel_unavailable(self, test_domain):
        with patch("protean.utils.telemetry._OTEL_AVAILABLE", False):
            tracer = get_tracer(test_domain)
            assert isinstance(tracer, _NoOpTracer)

    def test_get_meter_returns_noop_when_otel_unavailable(self, test_domain):
        with patch("protean.utils.telemetry._OTEL_AVAILABLE", False):
            meter = get_meter(test_domain)
            assert isinstance(meter, _NoOpMeter)

    def test_init_returns_none_when_otel_unavailable(self, test_domain):
        _enable_telemetry(test_domain)
        with patch("protean.utils.telemetry._OTEL_AVAILABLE", False):
            result = init_telemetry(test_domain)
            assert result is None

    def test_shutdown_safe_when_otel_unavailable(self, test_domain):
        with patch("protean.utils.telemetry._OTEL_AVAILABLE", False):
            shutdown_telemetry(test_domain)


class TestInitTelemetryConsoleExporter:
    """The console exporter needs no network."""

    def test_init_with_console_exporter(self, test_domain):
        _enable_telemetry(test_domain, exporter="console")
        result = init_telemetry(test_domain)

        assert isinstance(result, SDKTracerProvider)
        assert test_domain._otel_tracer_provider is result
        assert test_domain._otel_meter_provider is not None

        shutdown_telemetry(test_domain)

    def test_unknown_exporter_creates_providers_without_an_exporter(self, test_domain):
        _enable_telemetry(test_domain, exporter="unknown_exporter")
        # The SDK keeps its metric readers in a private attribute whose name
        # changes between releases, so the spy reads them from the constructor.
        with patch(
            "protean.utils.telemetry.SDKMeterProvider", wraps=SDKMeterProvider
        ) as meter_provider_spy:
            result = init_telemetry(test_domain)

        assert isinstance(result, SDKTracerProvider)
        assert result._active_span_processor._span_processors == ()
        assert not any(
            isinstance(reader, PeriodicExportingMetricReader)
            for reader in meter_provider_spy.call_args.kwargs["metric_readers"]
        )

        shutdown_telemetry(test_domain)

    def test_shutdown_resets_init_sentinel(self, test_domain):
        _enable_telemetry(test_domain, exporter="console")
        init_telemetry(test_domain)
        assert test_domain._otel_init_attempted is True

        shutdown_telemetry(test_domain)
        assert test_domain._otel_init_attempted is False


# ``str()`` of an exception group gives only its message and a count. A span
# description or a trace field holds a failure as one string, so ``str()`` would
# leave the reader with no cause. ``describe_exception`` names every member.
class TestDescribeException:
    def test_a_plain_exception_is_named_with_its_type(self):
        assert describe_exception(ValueError("bad input")) == "ValueError: bad input"

    def test_a_group_names_every_member(self):
        group = ExceptionGroup(
            "2 handler methods failed",
            [ConnectionError("warehouse unreachable"), KeyError("sku")],
        )

        described = describe_exception(group)

        assert "warehouse unreachable" in described
        assert "sku" in described
        assert "2 handler methods failed" in described
        assert "warehouse unreachable" not in str(group)

    def test_nested_groups_are_flattened(self):
        inner = ExceptionGroup("inner", [ValueError("deep")])
        outer = ExceptionGroup("outer", [inner, TypeError("shallow")])

        described = describe_exception(outer)

        assert "deep" in described
        assert "shallow" in described


# Without OpenTelemetry, the no-op shim sets the status. The status has to carry
# the same flattened description as with OpenTelemetry.
class TestSetSpanErrorWithoutOtel:
    def test_the_description_names_every_member_of_a_group(self):
        recorded = {}

        class _Span:
            def record_exception(self, exc):
                recorded["exc"] = exc

            def set_status(self, status, description=None):
                recorded["status"] = status
                recorded["description"] = description

        group = ExceptionGroup("2 handler methods failed", [ValueError("bad sku")])

        with patch("protean.utils.telemetry._OTEL_AVAILABLE", False):
            set_span_error(_Span(), group)

        assert recorded["status"] == "ERROR"
        assert "bad sku" in recorded["description"]


# ``describe_exception`` runs on paths that already handle a failure. A user
# exception with a broken ``__str__`` must not replace the failure being reported.
class TestDescribeExceptionNeverRaises:
    def test_an_unprintable_exception_is_described_not_raised(self):
        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("str exploded")

        assert describe_exception(Unprintable()) == "Unprintable: <unprintable>"

    def test_the_error_from_a_broken_str_is_logged(self, caplog):
        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("str exploded")

        with caplog.at_level(logging.DEBUG, logger="protean.utils.telemetry"):
            describe_exception(Unprintable())

        assert [r.getMessage() for r in caplog.records] == [
            "Could not render a Unprintable: RuntimeError('str exploded')"
        ]

    def test_a_self_referencing_group_does_not_recurse_forever(self):
        class Recursive(ExceptionGroup):
            @property
            def exceptions(self):
                return (self,)

        described = describe_exception(Recursive("loop", [ValueError("x")]))

        assert "nested too deeply" in described

    def test_a_very_wide_group_stops_rendering_once_it_has_enough(self):
        # The output and the work are both bounded. ``describe_exception`` never
        # renders the members past the budget, so the work on a failing path
        # stays bounded.
        group = ExceptionGroup(
            "many failed", [ValueError("x" * 200) for _ in range(40)]
        )

        described = describe_exception(group)

        assert "<truncated>" in described
        assert len(described) <= _DESCRIBE_MAX_LENGTH + 20
        assert described.count("ValueError") < 40

    def test_a_group_with_a_huge_message_is_capped_too(self):
        # A group's own message can be any length even with one short member, so
        # the group branch goes through the same cap.
        group = ExceptionGroup("m" * 5000, [ValueError("y")])

        assert len(describe_exception(group)) <= _DESCRIBE_MAX_LENGTH + 20
