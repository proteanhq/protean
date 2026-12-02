"""OpenTelemetry integration for Protean domains.

All OTEL interaction is funneled through this module. The rest of
the codebase never imports ``opentelemetry`` directly.

When the ``opentelemetry`` packages are not installed or telemetry is disabled,
every public function returns a no-op tracer or meter. Instrumentation code
therefore needs no conditional guards.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING, Any, Self

from protean.utils.eventing import TraceParent

if TYPE_CHECKING:
    # These imports let mypy and pyright resolve the names at each call site that
    # ``_OTEL_AVAILABLE`` guards. At run time the ``try``/``except ImportError``
    # block below binds them only when the optional ``opentelemetry`` packages are
    # installed.
    from opentelemetry import metrics as otel_metrics
    from opentelemetry import trace as otel_trace
    from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    from protean.domain import Domain

logger = logging.getLogger(__name__)

_OTEL_AVAILABLE = False

with contextlib.suppress(ImportError):
    from opentelemetry import metrics as otel_metrics
    from opentelemetry import trace as otel_trace
    from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    _OTEL_AVAILABLE = True


_TRACER_PROVIDER_KEY = "_otel_tracer_provider"
_METER_PROVIDER_KEY = "_otel_meter_provider"
_TELEMETRY_INIT_KEY = "_otel_init_attempted"
_PROMETHEUS_READER_KEY = "_otel_prometheus_reader"


def init_telemetry(domain: Domain) -> Any:
    """Create the tracer and meter providers from the domain's ``telemetry`` config.

    Returns the ``TracerProvider`` when telemetry is enabled, and ``None`` otherwise.
    Marks the domain, so the ``Domain`` properties attempt the setup only once.
    """
    setattr(domain, _TELEMETRY_INIT_KEY, True)

    config = domain.config.get("telemetry", {})
    if not config.get("enabled", False):
        return None

    if not _OTEL_AVAILABLE:
        logger.warning(
            "Telemetry is enabled but opentelemetry packages are not installed. "
            "Install with: pip install protean[telemetry]"
        )
        return None

    service_name = config.get("service_name") or domain.normalized_name
    resource_attrs: dict[str, Any] = {
        "service.name": service_name,
    }
    resource_attrs.update(config.get("resource_attributes", {}))
    resource = Resource.create(resource_attrs)

    tracer_provider = SDKTracerProvider(resource=resource)

    exporter = _build_span_exporter(config)
    if exporter is not None:
        tracer_provider.add_span_processor(BatchSpanProcessor(exporter))

    metric_readers = []
    metric_reader = _build_metric_reader(config)
    if metric_reader:
        metric_readers.append(metric_reader)

    # The Prometheus reader serves the /metrics endpoint.
    prometheus_reader = _build_prometheus_reader()
    if prometheus_reader is not None:
        metric_readers.append(prometheus_reader)

    meter_provider = SDKMeterProvider(
        resource=resource,
        metric_readers=metric_readers,
    )

    # Keep the providers on the domain, because the OTEL global provider can be set
    # only once. The functions get_tracer(), get_meter() and shutdown_telemetry()
    # read them from the domain.
    setattr(domain, _TRACER_PROVIDER_KEY, tracer_provider)
    setattr(domain, _METER_PROVIDER_KEY, meter_provider)
    if prometheus_reader is not None:
        setattr(domain, _PROMETHEUS_READER_KEY, prometheus_reader)

    logger.info(
        "OpenTelemetry initialized for domain '%s' (exporter=%s)",
        domain.name,
        config.get("exporter", "otlp"),
    )
    return tracer_provider


def get_tracer_provider(domain: Domain) -> Any:
    """Return the domain's ``TracerProvider``, or ``None`` if not initialized."""
    return getattr(domain, _TRACER_PROVIDER_KEY, None)


def get_meter_provider(domain: Domain) -> Any:
    """Return the domain's ``MeterProvider``, or ``None`` if not initialized."""
    return getattr(domain, _METER_PROVIDER_KEY, None)


def get_tracer(domain: Domain, name: str = "protean") -> Any:
    """Return the domain's ``Tracer``, or a no-op tracer when it has none."""
    if not _OTEL_AVAILABLE:
        return _NoOpTracer()

    provider = getattr(domain, _TRACER_PROVIDER_KEY, None)
    if provider is None:
        return otel_trace.get_tracer(name)

    return provider.get_tracer(name)


def get_meter(domain: Domain, name: str = "protean") -> Any:
    """Return the domain's ``Meter``, or a no-op meter when it has none."""
    if not _OTEL_AVAILABLE:
        return _NoOpMeter()

    provider = getattr(domain, _METER_PROVIDER_KEY, None)
    if provider is None:
        return otel_metrics.get_meter(name)

    return provider.get_meter(name)


def shutdown_telemetry(domain: Domain) -> None:
    """Flush and shut down the providers of *domain*, and clear its telemetry state.

    A later call can then set up telemetry, the metric instruments and the engine
    gauges again.
    """
    tracer_provider = getattr(domain, _TRACER_PROVIDER_KEY, None)
    if tracer_provider is not None and hasattr(tracer_provider, "shutdown"):
        tracer_provider.shutdown()
        setattr(domain, _TRACER_PROVIDER_KEY, None)

    meter_provider = getattr(domain, _METER_PROVIDER_KEY, None)
    if meter_provider is not None and hasattr(meter_provider, "shutdown"):
        meter_provider.shutdown()
        setattr(domain, _METER_PROVIDER_KEY, None)

    setattr(domain, _TELEMETRY_INIT_KEY, False)

    if hasattr(domain, _PROMETHEUS_READER_KEY):
        delattr(domain, _PROMETHEUS_READER_KEY)

    if hasattr(domain, _DOMAIN_METRICS_KEY):
        delattr(domain, _DOMAIN_METRICS_KEY)

    _engine_gauges_key = "_otel_engine_gauges_registered"
    if hasattr(domain, _engine_gauges_key):
        delattr(domain, _engine_gauges_key)


def _build_span_exporter(config: dict[str, Any]) -> Any:
    """Return the span exporter the config names, or ``None`` on failure."""
    exporter_name = config.get("exporter", "otlp")
    endpoint = config.get("endpoint")

    if exporter_name == "otlp":
        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (  # noqa: PLC0415
                OTLPSpanExporter,
            )

            kwargs: dict[str, Any] = {}
            if endpoint:
                kwargs["endpoint"] = endpoint
            return OTLPSpanExporter(**kwargs)
        except ImportError:
            logger.warning(
                "OTLP exporter requested but opentelemetry-exporter-otlp-proto-grpc "
                "is not installed. No spans will be exported."
            )
            return None
    elif exporter_name == "console":
        from opentelemetry.sdk.trace.export import ConsoleSpanExporter  # noqa: PLC0415

        return ConsoleSpanExporter()

    logger.warning(
        "Unknown telemetry exporter '%s'. No spans will be exported.", exporter_name
    )
    return None


def _build_metric_reader(config: dict[str, Any]) -> Any:
    """Return a reader for the configured metric exporter, or ``None`` on failure."""
    exporter_name = config.get("exporter", "otlp")

    if exporter_name == "otlp":
        try:
            from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (  # noqa: PLC0415
                OTLPMetricExporter,
            )

            endpoint = config.get("endpoint")
            kwargs: dict[str, Any] = {}
            if endpoint:
                kwargs["endpoint"] = endpoint
            return PeriodicExportingMetricReader(OTLPMetricExporter(**kwargs))
        except ImportError:
            logger.warning(
                "OTLP metric exporter requested but opentelemetry-exporter-otlp-proto-grpc "
                "is not installed. No metrics will be exported."
            )
            return None
    elif exporter_name == "console":
        from opentelemetry.sdk.metrics.export import (  # noqa: PLC0415
            ConsoleMetricExporter,
        )
        from opentelemetry.sdk.metrics.export import (  # noqa: PLC0415
            PeriodicExportingMetricReader as _PeriodicReader,
        )

        return _PeriodicReader(ConsoleMetricExporter())

    logger.warning(
        "Unknown telemetry exporter '%s'. No metrics will be exported.", exporter_name
    )
    return None


def _build_prometheus_reader() -> Any:
    try:
        from opentelemetry.exporter.prometheus import (  # noqa: PLC0415
            PrometheusMetricReader,
        )

        return PrometheusMetricReader()
    except ImportError:
        return None


def get_prometheus_text(domain: Domain) -> str | None:
    """Return the domain's metrics in the Prometheus text format.

    Returns ``None`` when the domain has no Prometheus reader. The domain has none
    when the exporter package is not installed or telemetry is disabled.
    """
    # Only a domain that ran init_telemetry() counts. A MagicMock returns a truthy
    # attribute, and the ``is not True`` test keeps such a test double from matching.
    if getattr(domain, _TELEMETRY_INIT_KEY, False) is not True:
        return None

    reader = getattr(domain, _PROMETHEUS_READER_KEY, None)
    if reader is None:
        return None

    try:
        from prometheus_client import generate_latest  # noqa: PLC0415

        return generate_latest().decode("utf-8")
    except ImportError:
        return None


def extract_context_from_traceparent(traceparent: Any) -> Any:
    """Convert a Protean ``TraceParent`` value object into an OTEL ``Context``.

    Pass the context as the ``context`` keyword of
    ``tracer.start_as_current_span()``. The new span then becomes a child of the
    trace that *traceparent* describes. Returns ``None`` when OTEL is not available or
    *traceparent* is ``None``.
    """
    if traceparent is None:
        return None

    if not _OTEL_AVAILABLE:
        return None

    from opentelemetry.propagate import extract  # noqa: PLC0415

    carrier = {"traceparent": traceparent.to_w3c()}
    return extract(carrier)


def inject_traceparent_from_context() -> Any:
    """Return the context of the active OTEL span as a Protean ``TraceParent``.

    Returns ``None`` when OTEL is not available or no span is active.
    """
    if not _OTEL_AVAILABLE:
        return None

    from opentelemetry.propagate import inject  # noqa: PLC0415

    carrier: dict[str, str] = {}
    inject(carrier)
    w3c_header = carrier.get("traceparent")
    if not w3c_header:
        return None

    return TraceParent.build(w3c_header)


def create_observation(value: float, attributes: dict[str, Any] | None = None) -> Any:
    """Create an OpenTelemetry ``Observation``, so the caller never imports OTel.

    Returns a no-op named tuple when the SDK is not installed. Callback code then
    needs no conditional guards.
    """
    if _OTEL_AVAILABLE:
        from opentelemetry.metrics import Observation  # noqa: PLC0415

        return Observation(value, attributes)

    return _NoOpObservation(value, attributes)


def instrument_fastapi_app(app: Any, **kwargs: Any) -> bool:
    """Instrument a FastAPI app with ``FastAPIInstrumentor``.

    Returns ``True`` when it instruments the app. Returns ``False`` when the
    instrumentor package is not installed or the app is already instrumented.
    """
    if getattr(app, "_is_instrumented_by_opentelemetry", False):
        return False

    try:
        from opentelemetry.instrumentation.fastapi import (  # noqa: PLC0415
            FastAPIInstrumentor,
        )
    except ImportError:
        logger.warning(
            "FastAPI telemetry instrumentation requires "
            "opentelemetry-instrumentation-fastapi. "
            "Install with: pip install protean[telemetry]"
        )
        return False

    FastAPIInstrumentor.instrument_app(app, **kwargs)
    return True


# Limits for `describe_exception`. The depth limit stops recursion into a
# self-referencing or deeply nested group. The length limit keeps a wide group from
# putting thousands of characters into a span description or a trace field.
_DESCRIBE_MAX_DEPTH = 5
_DESCRIBE_MAX_LENGTH = 2000


def describe_exception(exc: BaseException, _depth: int = 0) -> str:
    """Return the type and message of *exc*, or of every member when it is a group.

    ``str()`` of an exception group gives its own message and a member count, with
    no member. A span description or a trace field holds one string, and would show
    "2 sub-exceptions" with no cause, so this function lists the members.

    Never raises. It runs on paths that already handle a failure. A user exception
    whose ``__str__`` raises would otherwise replace the reported one.
    """
    try:
        if isinstance(exc, BaseExceptionGroup):
            if _depth >= _DESCRIBE_MAX_DEPTH:
                return f"{type(exc).__name__}: <nested too deeply to render>"
            # Stop at the length budget. A group with hundreds of members would
            # otherwise build a large string on a failure path.
            parts: list[str] = []
            budget = _DESCRIBE_MAX_LENGTH
            for inner in exc.exceptions:
                part = describe_exception(inner, _depth + 1)
                parts.append(part)
                budget -= len(part) + 2
                if budget <= 0:
                    parts.append("... <truncated>")
                    break
            # The length cap below still applies, because the group's own message
            # has no length limit and the last member can pass the budget.
            described = f"{exc.message}: " + "; ".join(parts)
        else:
            described = f"{type(exc).__name__}: {exc}"
    except Exception as render_error:  # noqa: BLE001 - a __str__ is user code; the result says it failed
        logger.debug("Could not render a %s: %r", type(exc).__name__, render_error)
        return f"{type(exc).__name__}: <unprintable>"

    if len(described) > _DESCRIBE_MAX_LENGTH:
        return described[:_DESCRIBE_MAX_LENGTH] + " ... <truncated>"
    return described


def set_span_error(span: Any, exc: BaseException) -> None:
    """Record an exception on a span and set its status to ERROR.

    Keeps the OTEL ``StatusCode`` access here, so other modules never need to import
    ``opentelemetry`` directly.
    """
    span.record_exception(exc)
    description = describe_exception(exc)
    if _OTEL_AVAILABLE:
        from opentelemetry.trace import StatusCode  # noqa: PLC0415

        span.set_status(StatusCode.ERROR, description=description)
    else:
        span.set_status("ERROR", description=description)


class _NoOpSpan:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def set_attribute(self, key: str, value: Any) -> None:
        pass

    def set_status(self, status: Any, description: str | None = None) -> None:
        pass

    def record_exception(self, exception: BaseException, **kwargs: Any) -> None:
        pass

    def end(self) -> None:
        pass

    @property
    def is_recording(self) -> bool:
        return False


class _NoOpTracer:
    def start_span(self, name: str, **kwargs: Any) -> _NoOpSpan:
        return _NoOpSpan()

    def start_as_current_span(self, name: str, **kwargs: Any) -> _NoOpSpan:
        return _NoOpSpan()


class _NoOpObservation:
    """Stand-in for ``opentelemetry.metrics.Observation`` when OTEL is not installed."""

    def __init__(self, value: float, attributes: dict[str, Any] | None = None) -> None:
        self.value = value
        self.attributes = attributes


class _NoOpCounter:
    def add(self, amount: float, attributes: dict[str, Any] | None = None) -> None:
        pass


class _NoOpHistogram:
    def record(self, amount: float, attributes: dict[str, Any] | None = None) -> None:
        pass


class _NoOpObservableGauge:
    """No-op observable gauge for when OTEL is not installed."""


class _NoOpMeter:
    def create_counter(self, name: str, **kwargs: Any) -> _NoOpCounter:
        return _NoOpCounter()

    def create_histogram(self, name: str, **kwargs: Any) -> _NoOpHistogram:
        return _NoOpHistogram()

    def create_up_down_counter(self, name: str, **kwargs: Any) -> _NoOpCounter:
        return _NoOpCounter()

    def create_observable_gauge(
        self, name: str, callbacks: Any = None, **kwargs: Any
    ) -> Any:
        return _NoOpObservableGauge()


_DOMAIN_METRICS_KEY = "_otel_domain_metrics"


class DomainMetrics:
    """OTel metric instruments of one domain.

    :func:`get_domain_metrics` creates one instance per domain on first use. The
    domain caches it for its lifetime.

    Args:
        domain: The domain whose meter creates the counters and histograms.
    """

    def __init__(self, domain: Domain) -> None:
        meter = get_meter(domain)

        self.command_processed = meter.create_counter(
            "protean.command.processed",
            description="Commands processed",
            unit="{command}",
        )
        self.command_expired = meter.create_counter(
            "protean.command.expired",
            description="Commands rejected because their deadline had passed",
            unit="{command}",
        )
        self.handler_invocations = meter.create_counter(
            "protean.handler.invocations",
            description="Handler invocations",
            unit="{invocation}",
        )
        self.handler_retried = meter.create_counter(
            "protean.handler.retried",
            description="Handler retries triggered by transient exceptions",
            unit="{retry}",
        )
        self.uow_commits = meter.create_counter(
            "protean.uow.commits",
            description="UoW commits",
            unit="{commit}",
        )
        self.outbox_published = meter.create_counter(
            "protean.outbox.published",
            description="Outbox messages published",
            unit="{message}",
        )
        self.outbox_failed = meter.create_counter(
            "protean.outbox.failed",
            description="Outbox publish failures",
            unit="{message}",
        )

        self.subscription_messages_processed = meter.create_counter(
            "protean.subscription.messages_processed",
            description="Messages processed by subscriptions",
            unit="{message}",
        )
        self.subscription_dlq_routed = meter.create_counter(
            "protean.subscription.dlq_routed",
            description="Messages routed to dead letter queue",
            unit="{message}",
        )
        self.subscription_retries = meter.create_counter(
            "protean.subscription.retries",
            description="Message retry attempts",
            unit="{retry}",
        )
        self.subscription_circuit_breaker_state = meter.create_counter(
            "protean.subscription.circuit_breaker.state",
            description="Subscription circuit breaker state transitions",
            unit="{transition}",
        )

        self.dlq_trimmed = meter.create_counter(
            "protean.dlq.trimmed",
            description="DLQ messages trimmed by retention policy",
            unit="{message}",
        )
        self.dlq_alerts = meter.create_counter(
            "protean.dlq.alerts",
            description="DLQ depth threshold alerts fired",
            unit="{alert}",
        )

        self.command_duration = meter.create_histogram(
            "protean.command.duration",
            description="Command processing latency",
            unit="s",
        )
        self.handler_duration = meter.create_histogram(
            "protean.handler.duration",
            description="Handler execution latency",
            unit="s",
        )
        self.uow_events_per_commit = meter.create_histogram(
            "protean.uow.events_per_commit",
            description="Events gathered per UoW commit",
            unit="{event}",
        )
        self.outbox_latency = meter.create_histogram(
            "protean.outbox.latency",
            description="Time from outbox write to publish",
            unit="s",
        )

        self.subscription_processing_duration = meter.create_histogram(
            "protean.subscription.processing_duration",
            description="Per-message processing duration in a subscription",
            unit="s",
        )


def get_domain_metrics(domain: Domain) -> DomainMetrics:
    """Return the ``DomainMetrics`` of *domain*, and create it on first use."""
    metrics = getattr(domain, _DOMAIN_METRICS_KEY, None)
    if metrics is None:
        metrics = DomainMetrics(domain)
        setattr(domain, _DOMAIN_METRICS_KEY, metrics)
    return metrics
