# OpenTelemetry integration

Protean ships with native OpenTelemetry (OTel) support for distributed tracing and metrics. When enabled, command processing, event handling, repository operations, and server message dispatch automatically emit OTel spans and metrics. Any APM backend (Datadog, Jaeger, Grafana Tempo, etc.) can receive them with zero user code changes.

## Installation

Install the telemetry extras alongside Protean:

```
pip install "protean[telemetry]"
```

This pulls in:

- `opentelemetry-api` and `opentelemetry-sdk`
- `opentelemetry-exporter-otlp-proto-grpc` (OTLP exporter)
- `opentelemetry-instrumentation-fastapi` (HTTP span auto-instrumentation)
- `opentelemetry-exporter-prometheus` (OTel metrics on the `/metrics` endpoint)

## Configuration

Enable telemetry in your `domain.toml`:

```
[telemetry]
enabled = true
service_name = "my-service"   # Defaults to the domain's normalized name
exporter = "otlp"             # "otlp" (default) or "console"
endpoint = "http://localhost:4317"  # OTLP collector endpoint (optional)
```

Only `enabled` is required. The [configuration reference](https://docs.proteanhq.com/dev/reference/configuration/#telemetry) lists every key with its default.

### Resource attributes

Add arbitrary resource attributes for your APM:

```
[telemetry]
enabled = true

[telemetry.resource_attributes]
"deployment.environment" = "production"
"service.version" = "1.2.0"
"team.name" = "platform"
```

These attributes appear on every span and metric exported by the domain.

Without the `opentelemetry` packages, the instrumentation does nothing. With the packages installed and telemetry off, Protean sets up no exporter or FastAPI instrumentation, and registers no Observatory gauges with OpenTelemetry. Its domain and engine instrumentation still uses OpenTelemetry's global providers. If your application sets a global `TracerProvider`, it receives those spans. If it sets a global `MeterProvider`, it receives those metrics.

In both cases, the Observatory still serves its infrastructure gauges at [`/metrics`](#the-metrics-endpoint).

______________________________________________________________________

## Automatic tracing

Protean instruments key operations across every layer of the stack. Each instrumentation point creates an OTel span with relevant attributes.

### Span catalog

#### Command processing

| Span name                 | Emitted by                   | Description                                                    |
| ------------------------- | ---------------------------- | -------------------------------------------------------------- |
| `protean.command.enrich`  | `CommandProcessor.enrich()`  | Command enrichment (identity, metadata, TraceParent injection) |
| `protean.command.process` | `CommandProcessor.process()` | Full command processing lifecycle                              |

**`protean.command.enrich` attributes:**

| Attribute              | Type   | Description                   |
| ---------------------- | ------ | ----------------------------- |
| `protean.command.type` | string | Command class type identifier |

**`protean.command.process` attributes:**

| Attribute                | Type   | Description                               |
| ------------------------ | ------ | ----------------------------------------- |
| `protean.command.type`   | string | Command class type identifier             |
| `protean.command.id`     | string | Command message ID (set after enrichment) |
| `protean.stream`         | string | Target stream name (set after enrichment) |
| `protean.correlation_id` | string | Correlation ID (when present)             |

#### Handler execution

| Span name                 | Emitted by               | Description                         |
| ------------------------- | ------------------------ | ----------------------------------- |
| `protean.handler.execute` | `HandlerMixin._handle()` | Individual handler method execution |

**Attributes:**

| Attribute              | Type   | Description                                                          |
| ---------------------- | ------ | -------------------------------------------------------------------- |
| `protean.handler.name` | string | Handler class name                                                   |
| `protean.handler.type` | string | Element type (`command_handler`, `event_handler`, `projector`, etc.) |

#### Query dispatch

| Span name                | Emitted by                  | Description            |
| ------------------------ | --------------------------- | ---------------------- |
| `protean.query.dispatch` | `QueryProcessor.dispatch()` | Query handler dispatch |

**Attributes:**

| Attribute              | Type   | Description                 |
| ---------------------- | ------ | --------------------------- |
| `protean.query.type`   | string | Query class type identifier |
| `protean.handler.name` | string | Query handler class name    |

#### Data layer

| Span name                        | Emitted by                          | Description                                                          |
| -------------------------------- | ----------------------------------- | -------------------------------------------------------------------- |
| `protean.repository.add`         | Repository / EventSourcedRepository | Persist an aggregate                                                 |
| `protean.repository.get`         | Repository / EventSourcedRepository | Load an aggregate by identity                                        |
| `protean.repository.get_or_none` | Repository / EventSourcedRepository | Load an aggregate by identity, or return `None` when it is not found |
| `protean.event_store.append`     | EventStore service                  | Append events/commands to the event store                            |
| `protean.uow.commit`             | UnitOfWork                          | Commit a Unit of Work transaction                                    |

**Repository attributes:**

| Attribute                 | Type   | Description                                       |
| ------------------------- | ------ | ------------------------------------------------- |
| `protean.aggregate.type`  | string | Aggregate class name                              |
| `protean.provider`        | string | Database provider name (CRUD and ES repositories) |
| `protean.repository.kind` | string | `"event_sourced"` (ES repositories only)          |

**Event store attributes:**

| Attribute                          | Type   | Description               |
| ---------------------------------- | ------ | ------------------------- |
| `protean.event_store.stream`       | string | Stream name               |
| `protean.event_store.message_type` | string | Event/command type        |
| `protean.event_store.position`     | int    | Resulting stream position |

**UoW attributes:**

| Attribute                   | Type | Description                           |
| --------------------------- | ---- | ------------------------------------- |
| `protean.uow.event_count`   | int  | Total events gathered                 |
| `protean.uow.session_count` | int  | Number of database sessions committed |

#### Server and outbox

| Span name                       | Emitted by      | Description                                |
| ------------------------------- | --------------- | ------------------------------------------ |
| `protean.engine.handle_message` | Engine          | Top-level message processing in the server |
| `protean.outbox.process`        | OutboxProcessor | Batch outbox processing tick               |
| `protean.outbox.publish`        | OutboxProcessor | Individual outbox message publish          |

**Engine attributes:**

| Attribute                   | Type   | Description                                                                    |
| --------------------------- | ------ | ------------------------------------------------------------------------------ |
| `protean.handler.name`      | string | Handler class name                                                             |
| `protean.message.type`      | string | Message class name                                                             |
| `protean.message.id`        | string | Message UUID                                                                   |
| `protean.stream_category`   | string | Stream category                                                                |
| `protean.worker_id`         | string | Worker process ID (multi-worker mode)                                          |
| `protean.subscription_type` | string | `command_dispatcher`, `event_handler`, `command_handler`, or `process_manager` |

**Outbox attributes:**

| Attribute                         | Type   | Description                                         |
| --------------------------------- | ------ | --------------------------------------------------- |
| `protean.outbox.batch_size`       | int    | Number of messages in the batch                     |
| `protean.outbox.processor_id`     | string | Subscription identifier                             |
| `protean.outbox.is_external`      | bool   | Whether this is an external broker dispatch         |
| `protean.outbox.message_id`       | string | Individual message ID                               |
| `protean.outbox.stream_category`  | string | Target stream                                       |
| `protean.outbox.message_type`     | string | Message class name                                  |
| `protean.outbox.successful_count` | int    | Successfully published messages in batch            |
| `protean.outbox.skipped`          | bool   | Message skipped (already claimed by another worker) |

### Span hierarchy

When the server processes a message, spans form a clean parent-child tree:

```
protean.engine.handle_message          (Engine)
  └── protean.handler.execute          (HandlerMixin)
        ├── protean.repository.get     (Repository)
        ├── protean.repository.add     (Repository)
        └── protean.uow.commit         (UnitOfWork)
              └── protean.event_store.append  (EventStore)
```

For command dispatch:

```
protean.command.process                (CommandProcessor)
  └── protean.handler.execute          (HandlerMixin)
        ├── protean.repository.add     (Repository)
        └── protean.uow.commit         (UnitOfWork)
```

Most spans (command process, handler execute, UoW commit, repository, event store, engine, outbox) are created with `record_exception=False` and `set_status_on_exception=False` so that Protean can record errors with precise context using `set_span_error()`. Lightweight spans like `command.enrich` and `query.dispatch` use OTel defaults for exception handling.

______________________________________________________________________

## Metrics

When telemetry is enabled, Protean records domain-operation metrics through OTel counters and histograms. These are created lazily per domain via the `DomainMetrics` class.

The [hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/#opentelemetry-metrics) lists every instrument with its unit and labels.

______________________________________________________________________

## TraceParent propagation

Protean propagates distributed trace context across message boundaries using the W3C `traceparent` header format.

### How it works

1. **Injection**: When a command is enriched (`CommandProcessor.enrich()`), the current OTel span context is serialized into a `TraceParent` value object and stored in `message.metadata.headers.traceparent`.
1. **Storage**: The `TraceParent` header travels with the message through the event store or broker, surviving serialization/deserialization.
1. **Extraction**: When the Engine processes a message (`handle_message()`), it extracts the `TraceParent` from message headers and passes it as the parent OTel context to `tracer.start_as_current_span()`.

This means a single distributed trace can span:

```
HTTP request (FastAPI)
  └── protean.command.process          (API server)
        └── protean.handler.execute    (API server, sync)
              └── protean.uow.commit   (API server)

    ... message persisted, picked up by server ...

protean.engine.handle_message          (Server, links to same trace)
  └── protean.handler.execute          (Server)
        └── protean.uow.commit         (Server)
```

The key functions are in `protean.utils.telemetry`:

- `inject_traceparent_from_context()`: Captures the current span as a `TraceParent` value object
- `extract_context_from_traceparent(traceparent)`: Converts a `TraceParent` back to an OTel `Context`

Domain-level correlation vs. distributed tracing

`TraceParent` provides *infrastructure* span lineage (parent-child spans in Jaeger/Datadog). Protean's `correlation_id` and `causation_id` provide *business* operation lineage (which command caused which event). The two kinds of lineage complement each other. OTel spans record `correlation_id` as the attribute `protean.correlation_id`, and handler, Unit of Work and outbox spans record `causation_id` as `protean.causation_id`. A span leaves an attribute out when it has no ID to record. The `traceparent` header carries neither ID. See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#relationship-to-opentelemetry) for the full picture.

______________________________________________________________________

## FastAPI auto-instrumentation

Protean provides a one-line integration to instrument your FastAPI application with OpenTelemetry:

```
from fastapi import FastAPI

from protean.integrations.fastapi import instrument_app

app = FastAPI()
instrument_app(app, domain)
```

This wraps `opentelemetry-instrumentation-fastapi` and uses the domain's tracer and meter providers, so HTTP request spans automatically become parents of any command/event processing spans created during the request.

### What gets instrumented

- Every HTTP request creates a span with standard semantic conventions (`http.method`, `http.route`, `http.status_code`)
- These HTTP spans parent `protean.command.process` and `protean.handler.execute` spans via OTel context propagation
- Incoming `traceparent` headers from upstream services are respected

### Options

```
instrument_app(
    app,
    domain,
    excluded_urls="health,ready",  # Skip health check endpoints
)
```

The call is safe even when `opentelemetry` is not installed. It returns `False` and logs a warning.

### Excluding Observatory endpoints

When the Observatory runs alongside your application, you may want to exclude its endpoints from tracing to keep its own requests out of your traces:

```
instrument_app(app, domain, excluded_urls="metrics,stream,api/health")
```

______________________________________________________________________

## The `/metrics` endpoint

With telemetry on and `opentelemetry-exporter-prometheus` installed, the Observatory's `/metrics` endpoint serves the OpenTelemetry metrics in the Prometheus format. The [metrics reference](https://docs.proteanhq.com/dev/reference/server/observability/#prometheus-metrics-get-metrics) says which metrics each path serves.

______________________________________________________________________

## Observatory vs OpenTelemetry

Protean offers two complementary observability paths:

|                    | Observatory                                                               | OpenTelemetry                                    |
| ------------------ | ------------------------------------------------------------------------- | ------------------------------------------------ |
| **Audience**       | Developer or operator who watches one deployment                          | Ops team shipping telemetry to Grafana/Datadog   |
| **Infrastructure** | Zero-config (Redis already present)                                       | Requires collector + backend + visualization     |
| **Data model**     | Flat `MessageTrace` events in time-ordered stream                         | Parent-child span trees with context propagation |
| **Query patterns** | XRANGE by handler/stream/time window                                      | TraceQL/PromQL in external tool                  |
| **Real-time**      | SSE via Redis Pub/Sub                                                     | Not applicable (batch export)                    |
| **Install**        | `pip install "protean[server,redis]"` (needs Redis as the default broker) | `pip install "protean[telemetry]"`               |

### When to use which

- **Observatory**: Debugging and live operations. Real-time SSE dashboard, REST API for trace history, zero configuration beyond a Redis default broker. The Observatory has no authentication, so it binds to `127.0.0.1` by default. See [Security](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/#security) before you scrape its metrics from another machine or expose it on a network.
- **OpenTelemetry**: Production monitoring. Vendor-agnostic spans and metrics exported to your APM platform. Distributed tracing across service boundaries.

They share instrumentation callsites but have independent emission paths. Both can run simultaneously without interference. The Observatory's trace emitter and OTel spans are emitted from the same code points in the Engine and handlers.

______________________________________________________________________

## APM setup guides

### Jaeger

Run Jaeger all-in-one with OTLP support:

```
docker run -d --name jaeger \
  -p 16686:16686 \
  -p 4317:4317 \
  jaegertracing/all-in-one:latest
```

Configure your domain:

```
[telemetry]
enabled = true
exporter = "otlp"
endpoint = "http://localhost:4317"
```

Open `http://localhost:16686` to view traces.

### Grafana Tempo + Grafana

```
# docker-compose.yml (excerpt)
services:
  tempo:
    image: grafana/tempo:latest
    ports:
      - "4317:4317"   # OTLP gRPC
      - "3200:3200"   # Tempo API
    command: ["-config.file=/etc/tempo.yml"]

  grafana:
    image: grafana/grafana:latest
    ports:
      - "3000:3000"
    environment:
      - GF_AUTH_ANONYMOUS_ENABLED=true
```

Point Protean at Tempo's OTLP endpoint:

```
[telemetry]
enabled = true
endpoint = "http://localhost:4317"
```

### Datadog

Use the Datadog Agent's OTLP ingest:

```
[telemetry]
enabled = true
exporter = "otlp"
endpoint = "http://localhost:4317"

[telemetry.resource_attributes]
"deployment.environment" = "production"
```

Configure the Datadog Agent to accept OTLP gRPC on port 4317.

### Console exporter (debugging)

For quick local debugging without an APM backend:

```
[telemetry]
enabled = true
exporter = "console"
```

Spans and metrics are printed to stdout.

______________________________________________________________________

## Next steps

- [Observability reference](https://docs.proteanhq.com/dev/reference/server/observability/index.md): Full Observatory API, trace events, and Prometheus metric reference
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Observatory setup, key metrics, alerting
- [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md): Domain context middleware and exception handlers
- [Engine Architecture](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md): How the engine manages subscriptions and lifecycle
- [Adding telemetry](https://docs.proteanhq.com/dev/community/contributing/telemetry/index.md): Conventions for a contributor who adds a span or a metric
