# Observability

Protean provides built-in observability for the async message processing pipeline. Two components work together to give you real-time visibility into how messages flow through the engine:

- **TraceEmitter**: Lightweight instrumentation embedded in the engine that emits structured trace events as messages are processed.
- **Protean Observatory**: A standalone monitoring server that subscribes to those trace events and exposes them through a dashboard, SSE stream, REST API, and Prometheus metrics endpoint.

The TraceEmitter writes to two Redis channels:

- **Pub/Sub** (`protean:trace`). Real-time fan-out for live SSE clients. The emitter checks `PUBSUB NUMSUB` and skips publishing when nobody is listening.
- **Stream** (`protean:traces`), Time-bounded history for the dashboard and REST API. Always writes when persistence is enabled (the default). Old entries are automatically trimmed using Redis `MINID` based on the configured retention period.

## Trace events

The TraceEmitter publishes structured `MessageTrace` events at key points in the message processing pipeline. Each trace event captures:

| Field            | Description                                                                                                                                                                                                                                                                                                       |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `event`          | Stage identifier (see table below)                                                                                                                                                                                                                                                                                |
| `domain`         | Domain name                                                                                                                                                                                                                                                                                                       |
| `stream`         | Stream category (e.g. `identity::customer`)                                                                                                                                                                                                                                                                       |
| `message_id`     | The message's `headers.id`. `message.acked` falls back to the broker entry ID when `headers.id` is empty. `message.nacked` and `message.dlq` carry the broker entry ID. A recovery `handler.failed` from EventStoreSubscription carries `pos-<position>`, and a circuit-breaker event carries the subscription ID |
| `message_type`   | Class name (e.g. `CustomerRegistered`)                                                                                                                                                                                                                                                                            |
| `status`         | `ok`, `error` or `retry`. `handler.skipped` carries `expired`, a recovery `handler.failed` carries `exhausted`, and a circuit-breaker event carries `opened`, `closed` or `half_open`                                                                                                                             |
| `handler`        | Handler class name (when applicable)                                                                                                                                                                                                                                                                              |
| `duration_ms`    | Processing time in milliseconds (handler stages)                                                                                                                                                                                                                                                                  |
| `error`          | Error message (failure stages)                                                                                                                                                                                                                                                                                    |
| `metadata`       | Extra context dict                                                                                                                                                                                                                                                                                                |
| `correlation_id` | Correlation chain identifier (shared by all messages in a business operation)                                                                                                                                                                                                                                     |
| `causation_id`   | Parent message identifier (the `headers.id` of the message that caused this one)                                                                                                                                                                                                                                  |
| `worker_id`      | Subscription instance that processed this message                                                                                                                                                                                                                                                                 |
| `timestamp`      | ISO 8601 UTC timestamp                                                                                                                                                                                                                                                                                            |

### Event types

| Event                                    | Emitted by                                         | When                                                                                                            |
| ---------------------------------------- | -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `handler.started`                        | Engine, `domain.process()`                         | Before a handler processes a message. `domain.process()` emits it for a command it handles in process           |
| `handler.completed`                      | Engine, `domain.process()`                         | After successful handler execution                                                                              |
| `handler.failed`                         | Engine, `domain.process()`, EventStoreSubscription | When a handler raises an exception. EventStoreSubscription emits it when recovery gives up on a failed position |
| `handler.skipped`                        | Engine                                             | When the engine skips a command whose deadline has passed                                                       |
| `pm.transition`                          | Engine                                             | After a process manager handles a message                                                                       |
| `message.acked`                          | StreamSubscription                                 | After a message is acknowledged                                                                                 |
| `message.nacked`                         | StreamSubscription, BrokerSubscription             | When a message is returned for a retry                                                                          |
| `message.dlq`                            | StreamSubscription, BrokerSubscription             | When a message is moved to the dead letter queue                                                                |
| `outbox.published`                       | OutboxProcessor                                    | After a message is published to the broker                                                                      |
| `outbox.failed`                          | OutboxProcessor                                    | When outbox publishing fails                                                                                    |
| `outbox.external_published`              | OutboxProcessor (external)                         | After a message is published to an external broker                                                              |
| `outbox.external_failed`                 | OutboxProcessor (external)                         | When publishing to an external broker fails                                                                     |
| `subscription.circuit_breaker.opened`    | StreamSubscription                                 | When the circuit breaker opens                                                                                  |
| `subscription.circuit_breaker.half_open` | StreamSubscription                                 | When an open breaker allows a single probe read                                                                 |
| `subscription.circuit_breaker.closed`    | StreamSubscription                                 | When the breaker closes again                                                                                   |

In the Observatory dashboard, you can group and filter trace events by business operation with the `correlation_id` and `causation_id` fields. For a complete guide on how these IDs propagate through the system, see [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md).

## Trace persistence and retention

By default, the TraceEmitter persists trace events to a Redis Stream (`protean:traces`) for 7 days. This allows the dashboard and REST API to serve historical data even after SSE clients disconnect.

### Configuration

Set `trace_retention_days` in your domain configuration:

```
# domain.toml
[observatory]
trace_retention_days = 7   # Default: 7 days. Set to 0 to disable persistence.
```

When `trace_retention_days` is set to `0`, persistence is disabled and only real-time Pub/Sub streaming is available. The REST API trace endpoints will return empty results.

Old entries are automatically trimmed using Redis `MINID`-based trimming on every write, so no separate cleanup process is needed.

## Zero-overhead design

The TraceEmitter is designed to add no measurable overhead when nobody is listening and persistence is disabled:

1. **Lazy initialization**: The Redis connection is not established until the first emit call.
1. **Subscriber check**: Before serializing any trace, the emitter runs `PUBSUB NUMSUB` to check if anyone is subscribed to the trace channel. This result is cached for 2 seconds.
1. **Short-circuit**: If no Pub/Sub subscribers are found *and* persistence is disabled (`trace_retention_days = 0`), `emit()` returns immediately without constructing or serializing the `MessageTrace`.
1. **Silent failure**: If Redis is unavailable or publishing fails, the error is logged at DEBUG level and swallowed. Tracing never affects message processing.

When persistence is enabled (the default), the emitter always writes to the Stream. It writes even when no SSE clients are connected. The Pub/Sub broadcast is still conditional on subscriber count.

## Protean Observatory

The Observatory is a standalone FastAPI server that subscribes to trace events and provides multiple monitoring interfaces. It runs on its own port (default 9000), separate from your application.

### Starting the Observatory

```
# fragment
from protean.server.observatory import Observatory

# Single domain
observatory = Observatory(domains=[domain])
observatory.run(port=9000)

# Multi-domain monitoring
observatory = Observatory(domains=[identity, catalogue, orders])
observatory.run(port=9000)
```

For deployment with uvicorn directly:

```
from protean import Domain

identity = Domain(name="identity")
```

```
catalogue = Domain(name="catalogue")
```

```
# fragment
from protean.server.observatory import create_observatory_app

app = create_observatory_app(domains=[identity, catalogue])

# Then run with: uvicorn my_module:app --host 0.0.0.0 --port 9000
```

### Endpoints

#### Dashboard: `GET /`

An embedded HTML dashboard that connects to the SSE stream and displays real-time message flow. Open `http://localhost:9000` in your browser.

The sidebar links to these pages:

| Page                  | Shows                                                                             |
| --------------------- | --------------------------------------------------------------------------------- |
| `GET /`               | Overview                                                                          |
| `GET /handlers`       | Registered handlers                                                               |
| `GET /processes`      | Process manager instances                                                         |
| `GET /eventstore`     | Event store streams                                                               |
| `GET /timeline`       | Event timeline, correlation chains and the Traces tab                             |
| `GET /messages`       | Failed messages and dead-lettered messages, in a **Failed** tab and a **DLQ** tab |
| `GET /infrastructure` | Status of each adapter                                                            |
| `GET /domain`         | Domain Visualizer: topology, event flows and process managers                     |

The DLQ tab has a filter and buttons to inspect, replay, or purge entries. These are the same operations available through the [`protean dlq`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md) CLI commands and the `/api/dlq/*` REST endpoints documented below.

#### SSE stream: `GET /stream`

Server-Sent Events endpoint for real-time trace streaming. Supports server-side filtering via query parameters:

| Parameter | Description                   | Example                      |
| --------- | ----------------------------- | ---------------------------- |
| `domain`  | Filter by domain name         | `?domain=identity`           |
| `stream`  | Filter by stream category     | `?stream=identity::customer` |
| `event`   | Filter by event type (glob)   | `?event=handler.*`           |
| `type`    | Filter by message type (glob) | `?type=Customer*`            |

```
# Stream all events
curl -N http://localhost:9000/stream

# Stream only handler failures
curl -N "http://localhost:9000/stream?event=handler.failed"

# Stream events for a specific domain and stream
curl -N "http://localhost:9000/stream?domain=identity&stream=identity::customer"
```

Each SSE message has `event: trace` and a JSON `data` payload matching the `MessageTrace` structure. When a Redis call raises a `ConnectionError`, the endpoint sends one `event: error` message with `{"error": "Redis not available"}` and ends the body.

#### Health: `GET /api/health`

Infrastructure health check returning broker connectivity, version, memory usage, and throughput:

```
{
  "status": "ok",
  "domains": ["identity", "catalogue"],
  "infrastructure": {
    "redis": {
      "healthy": true,
      "version": "7.2.4",
      "connected_clients": 5,
      "memory": "2.50M",
      "uptime_seconds": 86400,
      "ops_per_sec": 142
    }
  }
}
```

#### Outbox: `GET /api/outbox`

Outbox message counts per domain, broken down by status:

```
{
  "identity": {
    "status": "ok",
    "counts": {"PENDING": 3, "PUBLISHED": 1250, "FAILED": 0}
  }
}
```

#### Streams: `GET /api/streams`

Redis stream lengths, message counts, and consumer group information:

```
{
  "message_counts": {"total_messages": 2139, "in_flight": 5},
  "streams": {"count": 8},
  "consumer_groups": {"identity::user": [...]}
}
```

#### Stats: `GET /api/stats`

Outbox status, stream message counts and stream names in one response, for the dashboard.

#### Consumers: `GET /api/consumers`

The pending count and idle time of each consumer, across every stream and consumer group.

#### Workers: `GET /api/workers`

One entry for each engine process, identified by hostname and process ID. The endpoint groups the Redis consumers by engine process, because one engine can run several subscriptions. The throughput of each worker comes from the trace stream.

#### Trace history: `GET /api/traces`

Query persisted trace history from the Redis Stream. Returns traces in reverse chronological order (newest first).

Every `/api/traces` endpoint returns status 503 with `"error": "Redis not available"` in the body when a Redis call raises a `ConnectionError`. The statistics, timeline and overview endpoints return a [cached result](#trace-overview-get-apitracesoverview) for up to 3 seconds before they read Redis again. Any other Redis error, such as a `TimeoutError`, gives status 500.

| Parameter    | Description                             | Default |
| ------------ | --------------------------------------- | ------- |
| `count`      | Number of traces to return (1--1000)    | `200`   |
| `domain`     | Filter by domain name                   | all     |
| `stream`     | Filter by stream category               | all     |
| `event`      | Filter by event type                    | all     |
| `message_id` | Filter by message ID (lifecycle lookup) | all     |

```
# Recent 200 traces
curl http://localhost:9000/api/traces

# Last 50 traces for a specific domain
curl "http://localhost:9000/api/traces?count=50&domain=identity"

# Trace the lifecycle of a specific message
curl "http://localhost:9000/api/traces?message_id=abc-123-def"
```

The `message_id` filter returns all trace events for a single message across its entire lifecycle (handler.started, handler.completed, message.acked, etc.), making it useful for debugging individual message flows.

```
{
  "traces": [
    {
      "event": "handler.completed",
      "domain": "identity",
      "stream": "identity::customer",
      "message_id": "abc-123",
      "message_type": "CustomerRegistered",
      "status": "ok",
      "handler": "CustomerProjector",
      "duration_ms": 12.5,
      "timestamp": "2025-01-15T10:30:00Z",
      "_stream_id": "1705312200000-0"
    }
  ],
  "count": 1
}
```

#### Trace statistics: `GET /api/traces/stats`

Aggregated statistics over a time window, including event type breakdown, error rate, and average handler latency.

| Parameter | Description                                    | Default |
| --------- | ---------------------------------------------- | ------- |
| `window`  | Time window: `5m`, `15m`, `1h`, `24h`, or `7d` | `5m`    |

```
# Stats for the last 5 minutes
curl http://localhost:9000/api/traces/stats

# Stats for the last 24 hours
curl "http://localhost:9000/api/traces/stats?window=24h"
```

```
{
  "window": "5m",
  "counts": {
    "handler.started": 42,
    "handler.completed": 40,
    "handler.failed": 2,
    "message.acked": 40,
    "outbox.published": 15
  },
  "error_count": 2,
  "error_rate": 1.44,
  "avg_latency_ms": 8.75,
  "total": 139
}
```

The `error_rate` is the percentage of trace events that are error types (`handler.failed` or `message.dlq`). The `avg_latency_ms` is calculated from `handler.completed` events only.

#### Trace timeline: `GET /api/traces/timeline`

Counts of trace events in equal time buckets across the window. It takes the same `window` parameter as `/api/traces/stats`.

#### Trace overview: `GET /api/traces/overview`

The statistics and the timeline in one response, read in one scan of the trace stream. It takes the same `window` parameter. The three endpoints share a cache that holds each window's result for 3 seconds.

#### Failed traces: `GET /api/traces/failed`

The `handler.failed` and `message.dlq` trace events of a time range.

| Parameter      | Description                                    | Default |
| -------------- | ---------------------------------------------- | ------- |
| `window`       | Time window: `5m`, `15m`, `1h`, `24h`, or `7d` | `5m`    |
| `start`        | Start of a custom range (ISO 8601)             | none    |
| `end`          | End of a custom range (ISO 8601)               | none    |
| `handler`      | Filter by handler name                         | all     |
| `message_type` | Filter by message type                         | all     |
| `limit`        | Page size (1 to 200)                           | `25`    |
| `offset`       | Number of entries to skip                      | `0`     |

#### Trace detail: `GET /api/traces/{stream_id}`

One trace event, looked up by its Redis stream ID. `GET /api/traces` returns that ID as `_stream_id`.

An unknown ID returns 404. An entry that does not decode returns 500, and `GET /api/traces` leaves that entry out.

#### Handlers: `GET /api/handlers`

Every registered handler with its trace metrics and subscription status, and a summary.

| Parameter | Description                                    | Default |
| --------- | ---------------------------------------------- | ------- |
| `window`  | Time window: `5m`, `15m`, `1h`, `24h`, or `7d` | `5m`    |

#### Handler detail: `GET /api/handlers/{name}`

One handler, looked up by its class name, with its trace metrics, subscription status and recent messages.

| Parameter       | Description                                    | Default |
| --------------- | ---------------------------------------------- | ------- |
| `window`        | Time window: `5m`, `15m`, `1h`, `24h`, or `7d` | `5m`    |
| `message_count` | Number of recent messages                      | `20`    |

#### Process managers: `GET /api/processes`

Every process manager with its metrics, subscription status and instance count, and a summary.

| Parameter | Description                                    | Default |
| --------- | ---------------------------------------------- | ------- |
| `window`  | Time window: `5m`, `15m`, `1h`, `24h`, or `7d` | `5m`    |

#### Process manager instances: `GET /api/processes/{name}/instances`

The instances of one process manager, looked up by its class name.

| Parameter | Description                           | Default |
| --------- | ------------------------------------- | ------- |
| `limit`   | Maximum number of instances to return | `50`    |

#### Event store streams: `GET /api/eventstore/streams`

The stream of each aggregate, with its instance count and head position, a summary, and the outbox counts of each domain.

#### Infrastructure status: `GET /api/infrastructure/status`

Server information, and the provider and connection status of the database, the broker, the event store and the cache. The endpoint checks the first domain's adapters.

#### Domain graph: `GET /api/domain/ir`

The domain's intermediate representation as a graph: nodes, links, clusters, flows and statistics.

#### Event timeline: `/api/timeline/*`

These endpoints read the event store.

| Endpoint                                                       | Returns                                                       |
| -------------------------------------------------------------- | ------------------------------------------------------------- |
| `GET /api/timeline/events`                                     | A page of events from `$all`, with filters                    |
| `GET /api/timeline/events/{message_id}`                        | One event with its full payload and metadata                  |
| `GET /api/timeline/stats`                                      | Summary statistics                                            |
| `GET /api/timeline/correlation/{correlation_id}`               | Every message of a correlation chain, with its causation tree |
| `GET /api/timeline/aggregate/{stream_category}/{aggregate_id}` | The event history of one aggregate instance                   |
| `GET /api/timeline/traces/recent`                              | The most recent correlation chains                            |
| `GET /api/timeline/traces/search`                              | Chains that match an aggregate, event, command or stream      |

Three of them take query parameters:

- `/api/timeline/events`: `cursor`, `limit`, `order` (`asc` or `desc`), `stream_category`, `event_type`, `aggregate_id` and `kind` (`EVENT` or `COMMAND`).
- `/api/timeline/traces/recent`: `limit`.
- `/api/timeline/traces/search`: `aggregate_id`, `event_type`, `command_type`, `stream_category` and `limit`. A request with none of the first four returns 400.

`limit` defaults to 50 and is at most 200.

#### Subscriptions: `GET /api/subscriptions`

Subscription lag status for all domains. Returns per-subscription lag, pending count, DLQ depth, and summary aggregation. The endpoint queries infrastructure directly, so it works without the engine running.

```
curl http://localhost:9000/api/subscriptions
```

```
{
  "identity": {
    "status": "ok",
    "subscriptions": [
      {
        "name": "identity-customer-projector-customer",
        "handler_name": "CustomerProjector",
        "subscription_type": "event_store",
        "stream_category": "customer",
        "lag": 0,
        "lag_seconds": 0.0,
        "pending": 0,
        "current_position": "42",
        "head_position": "42",
        "status": "ok",
        "consumer_count": 0,
        "dlq_depth": 0
      }
    ],
    "summary": {
      "total": 3,
      "ok": 2,
      "lagging": 1,
      "unknown": 0,
      "total_lag": 5,
      "total_pending": 3,
      "total_dlq": 0
    }
  }
}
```

#### DLQ Messages: `GET /api/dlq`

List the dead letter queue messages across subscriptions. Returns messages sorted by failure time (newest first).

The `/api/dlq` endpoints cover the first domain passed to `Observatory`. They read and write each of its DLQ streams on the broker that holds the stream. A subscriber's DLQ stream is on the broker its `broker=` option names. Every other DLQ stream is on the `default` broker. When handlers share a stream on one broker, the endpoints read its entries once.

When only some of the selected streams are on a broker with dead letter queue support, an endpoint serves those streams and leaves out the others. For each stream it leaves out, it logs a warning, `observatory.dlq_stream_skipped`, with the stream and the broker. When none of the selected streams is on a broker with support, `GET /api/dlq` returns status 501 and the other endpoints return 503.

When a broker that a subscriber names fails, for example because it is unreachable, `GET /api/dlq` lists the entries of the other brokers. It logs a warning, `observatory.dlq_broker_failed`, with the broker and the error. It returns status 500 when the `default` broker fails, or when every broker it reads fails. The other endpoints return 500 when a broker they read fails.

| Parameter      | Description               | Default |
| -------------- | ------------------------- | ------- |
| `subscription` | Filter by stream category | all     |
| `limit`        | Page size (1 to 200)      | `25`    |
| `offset`       | Number of entries to skip | `0`     |

```
# List the DLQ messages of every subscription
curl http://localhost:9000/api/dlq

# Filter by subscription
curl "http://localhost:9000/api/dlq?subscription=order&limit=50"
```

```
{
  "entries": [
    {
      "dlq_id": "1705312200000-0",
      "original_id": "abc-123",
      "stream": "order",
      "consumer_group": "tests.order_handler.OrderEventHandler",
      "failure_reason": "ConnectionError: database unavailable",
      "failed_at": "2025-01-15T10:30:00Z",
      "retry_count": 3,
      "dlq_stream": "order:dlq"
    }
  ],
  "total_count": 1
}
```

#### DLQ Inspect: `GET /api/dlq/{dlq_id}`

Inspect a single DLQ message with full payload details.

```
curl http://localhost:9000/api/dlq/1705312200000-0
```

#### DLQ Replay: `POST /api/dlq/{dlq_id}/replay`

Replay a single DLQ message back to its original stream for reprocessing.

```
curl -X POST http://localhost:9000/api/dlq/1705312200000-0/replay
```

```
{"status": "ok", "replayed": true, "target_stream": "order"}
```

#### DLQ Replay All: `POST /api/dlq/replay-all`

Replay all DLQ messages for a subscription. The `subscription` query parameter is required.

```
curl -X POST "http://localhost:9000/api/dlq/replay-all?subscription=order"
```

```
{"status": "ok", "replayed": 5, "target_stream": "order"}
```

#### DLQ Purge: `DELETE /api/dlq`

Purge all DLQ messages for a subscription. The `subscription` query parameter is required.

```
curl -X DELETE "http://localhost:9000/api/dlq?subscription=order"
```

```
{"status": "ok", "purged": 5}
```

#### Queue Depth: `GET /api/queue-depth`

Queue depth snapshot for backpressure visualization. Returns outbox pending counts per domain, per-stream XLEN, and per-consumer-group XPENDING.

#### Delete traces: `DELETE /api/traces`

Clear all persisted trace history from the Redis Stream.

```
curl -X DELETE http://localhost:9000/api/traces
```

```
{"status": "ok", "deleted": true}
```

#### Prometheus metrics: `GET /metrics`

Metrics in Prometheus text exposition format, suitable for scraping by Prometheus, Grafana Agent, or any compatible collector:

```
# HELP protean_outbox_pending_count Current pending outbox messages
# TYPE protean_outbox_pending_count gauge
protean_outbox_pending_count{domain="identity"} 3

# HELP protean_broker_up Broker health (1=up, 0=down)
# TYPE protean_broker_up gauge
protean_broker_up 1

# HELP protean_broker_memory_bytes Broker memory usage in bytes
# TYPE protean_broker_memory_bytes gauge
protean_broker_memory_bytes 2621440

# HELP protean_stream_messages_total Total messages in streams
# TYPE protean_stream_messages_total gauge
protean_stream_messages_total 2139

# HELP protean_stream_pending Pending (in-flight) messages
# TYPE protean_stream_pending gauge
protean_stream_pending 5

# HELP protean_projection_staleness_seconds Seconds a projection is behind its source events
# TYPE protean_projection_staleness_seconds gauge
protean_projection_staleness_seconds{domain="identity",projection="UserDirectory"} 0
```

The endpoint emits these gauges unless OpenTelemetry is on and the `opentelemetry-exporter-prometheus` package is installed. In that case it returns the OpenTelemetry metrics, which include most of these gauges but not the stream and per-consumer gauges. The OpenTelemetry exporter also names the broker operations gauge `protean_broker_ops_per_sec_per_second`; see [OpenTelemetry integration](#opentelemetry-integration).

The two paths also differ when a broker is missing. When the domain has no default broker, or the broker's health check raises an error, the OpenTelemetry broker gauges report 0, and the plain gauges for the broker and the streams are left out. The per-consumer gauges come from the first domain with a Redis broker. They are left out only when no domain has one or Redis cannot be read.

| Metric                                   | Type  | Description                                                                                            |
| ---------------------------------------- | ----- | ------------------------------------------------------------------------------------------------------ |
| `protean_outbox_pending_count`           | gauge | Pending outbox messages (per domain)                                                                   |
| `protean_broker_up`                      | gauge | Broker health (1=up, 0=down)                                                                           |
| `protean_broker_memory_bytes`            | gauge | Broker memory usage in bytes                                                                           |
| `protean_broker_connected_clients`       | gauge | Number of connected broker clients                                                                     |
| `protean_broker_ops_per_sec`             | gauge | Broker operations per second                                                                           |
| `protean_stream_messages_total`          | gauge | Total messages across all streams                                                                      |
| `protean_stream_pending`                 | gauge | Pending (in-flight) messages                                                                           |
| `protean_streams_count`                  | gauge | Number of active streams                                                                               |
| `protean_consumer_groups_count`          | gauge | Number of consumer groups                                                                              |
| `protean_subscription_consumer_lag`      | gauge | Messages behind stream head (per subscription)                                                         |
| `protean_subscription_lag_seconds`       | gauge | Seconds since the last processed position (per event-store subscription); not emitted when unavailable |
| `protean_subscription_pending_messages`  | gauge | Unacknowledged messages (per subscription)                                                             |
| `protean_subscription_dlq_depth`         | gauge | Dead letter queue depth (per subscription)                                                             |
| `protean_subscription_status`            | gauge | Subscription health: 1=ok, 0=not ok                                                                    |
| `protean_projection_staleness_seconds`   | gauge | Seconds a projection is behind its source events (per projection)                                      |
| `protean_consumer_pending`               | gauge | Unacknowledged messages (per consumer)                                                                 |
| `protean_consumer_idle_ms`               | gauge | Idle time in milliseconds (per consumer)                                                               |
| `protean_db_pool_size`                   | gauge | Database connection pool size                                                                          |
| `protean_db_pool_checked_out`            | gauge | Checked-out database connections                                                                       |
| `protean_db_pool_checked_in`             | gauge | Available database connections                                                                         |
| `protean_db_pool_overflow`               | gauge | Overflow database connections                                                                          |
| `protean_broker_pool_active_connections` | gauge | Active broker pool connections                                                                         |

### Prometheus scrape configuration

The [monitoring guide](https://docs.proteanhq.com/dev/guides/server/monitoring/#prometheus-scrape-configuration) has the scrape configuration for `prometheus.yml`.

### CORS configuration

The Observatory enables CORS by default to allow browser-based dashboards. You can customize the allowed origins:

```
# fragment
from protean.server.observatory import Observatory

observatory = Observatory(
    domains=[domain],
    enable_cors=True,
    cors_origins=["https://monitoring.example.com"],
)
```

## Prerequisites

The observability system requires **Redis** as the message broker. The TraceEmitter uses Redis Pub/Sub (channel `protean:trace`) as the transport between the engine and the Observatory. When you use the `InlineBroker` (the default for development), the TraceEmitter does nothing. It raises no errors and adds no overhead.

The Observatory server requires the `server` extra, which installs `fastapi`, `uvicorn` and `jinja2`:

```
pip install "protean[server]"
```

## OpenTelemetry integration

For production APM environments, Protean supports native OpenTelemetry distributed tracing and metrics alongside the Observatory. When OTel is enabled, spans cover every layer of the stack (commands, handlers, UoW, repositories, event store, server, outbox). The `/metrics` endpoint then switches automatically to OTel-powered Prometheus exposition.

See [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md) for configuration, the span catalog, APM setup guides and TraceParent propagation. The [hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/#opentelemetry-metrics) lists the metrics.

## Next steps

- [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md): Distributed tracing, metrics, APM setup, and TraceParent propagation with OpenTelemetry
- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): End-to-end traceability across commands and events
- [Engine Architecture](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md): How the engine manages subscriptions and lifecycle
- [Running the Server](https://docs.proteanhq.com/dev/guides/server/index.md): CLI options, deployment, and monitoring
- [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): StreamSubscription vs EventStoreSubscription
