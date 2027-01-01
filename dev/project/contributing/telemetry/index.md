# Adding telemetry

Protean's own spans and metrics go through one module, `src/protean/utils/telemetry.py`. Follow these conventions when you add instrumentation to the framework. To turn telemetry on in an application, see [OpenTelemetry integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md).

## Import rule

Instrumented code never imports `opentelemetry`. The imports are in `src/protean/utils/telemetry.py`. The one exception is `src/protean/integrations/logging/`, which reads the current span's IDs for log records. When you need a new OpenTelemetry capability, such as span links or baggage, add a helper to `telemetry.py` and call the helper from the instrumented code. [ADR-0008](https://docs.proteanhq.com/dev/adr/0008-centralized-telemetry-gateway-and-traceparent-bridging/index.md) gives the reasons.

## No-op fallbacks

Instrumented code runs without a check for telemetry:

- The module imports `opentelemetry` once, at the top, and continues when the packages are missing.
- Without the packages, `domain.tracer` and `domain.meter` return `_NoOpTracer` and `_NoOpMeter`, whose methods do nothing.
- With the packages and telemetry off, they return the tracer and meter of the OpenTelemetry API. The tracer records nothing until the application sets a global `TracerProvider`, and the meter records nothing until it sets a global `MeterProvider`.
- `with tracer.start_as_current_span()` works with each of these tracers, so instrumented code needs no condition around it.

## Adding a span

Use this pattern wherever you add a span:

```
from protean.utils.telemetry import set_span_error

_cache = {"sku-1": "Blue mug"}


def cache_get(key: str) -> str:
    with domain.tracer.start_as_current_span(
        "protean.cache.get",
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attribute("protean.cache.key", key)
        try:
            return _cache[key]  # the actual work
        except Exception as exc:
            set_span_error(span, exc)
            raise
```

- **Tracer**: Read `domain.tracer`. The first read sets up the configured exporter. `get_tracer(domain)` skips that setup.
- **Span name**: `protean.<subsystem>.<operation>`, such as `protean.cache.get` or `protean.broker.publish`.
- **Attribute name**: `protean.<subsystem>.<attribute>`, such as `protean.cache.key` or `protean.broker.stream`.
- **Errors**: Pass `record_exception=False` and `set_status_on_exception=False`, then call `set_span_error(span, exc)` in your `except` block.

By default OpenTelemetry records every exception that leaves the span's context manager, including one that the caller expects and handles. The explicit call marks a span as failed only for a genuine failure, and records the exception where the code knows most about it. It also keeps the `StatusCode` import inside the telemetry module.

## Adding a metric

The `DomainMetrics` class in `src/protean/utils/telemetry.py` defines every counter and histogram.

1. Create the instrument in `DomainMetrics.__init__()`:

   ```
   # fragment
   self.my_new_counter = meter.create_counter(
       name="protean.subsystem.metric_name",
       unit="{item}",
       description="What this measures",
   )
   ```

1. Record a value where the event happens:

   ```
   # fragment
   from protean.utils.telemetry import get_domain_metrics

   metrics = get_domain_metrics(domain)
   metrics.my_new_counter.add(1, {"label_name": label_value})
   ```

1. Add a row to the [metrics reference](https://docs.proteanhq.com/dev/reference/server/hardening/#opentelemetry-metrics).

Name and type the instrument by these conventions:

- **Metric name**: `protean.<subsystem>.<metric>`, such as `protean.cache.hits`.
- **Unit**: `"s"` for seconds, `"{item}"` for counts and `"By"` for bytes.
- **Labels**: Pass them with each `.add()` or `.record()` call.
- **Instrument type**: Use a counter for events that happened, such as commands processed. Use a histogram for a distribution, such as latency.

`get_domain_metrics(domain)` creates one `DomainMetrics` instance for each domain on the first call, and `shutdown_telemetry()` clears it.

## Carrying the trace across a new message path

A new subscription type, or a new way for commands to enter the system, has to carry the trace across the message boundary. Without both steps, the trace breaks there.

- **When you create a message**: Call `inject_traceparent_from_context()` and store the result in the message's `MessageHeaders.traceparent`.
- **When a message arrives**: Call `extract_context_from_traceparent(msg.metadata.headers.traceparent)` and pass the result as `context=` to `start_as_current_span()`.
