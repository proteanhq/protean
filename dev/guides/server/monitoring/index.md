# Monitoring

Protean includes a built-in monitoring server called the **Observatory** that provides real-time visibility into the message processing pipeline.

For basic server usage, see [Run the Server](https://docs.proteanhq.com/dev/guides/server/index.md). For production deployment patterns, see [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md).

## Protean Observatory

Start the Observatory alongside your engine to get a dashboard, REST API, SSE stream, and Prometheus metrics endpoint:

```
from protean import Domain
from protean.server.observatory import Observatory

domain = Domain(name="Shop")

observatory = Observatory(domains=[domain])

if __name__ == "__main__":
    observatory.run(port=9000)
```

The Observatory exposes:

| Endpoint                 | Description                                           |
| ------------------------ | ----------------------------------------------------- |
| `GET /`                  | Live HTML dashboard                                   |
| `GET /stream`            | SSE real-time trace events (filterable)               |
| `GET /api/health`        | Broker health, version, memory, ops/sec               |
| `GET /api/outbox`        | Outbox message counts per domain                      |
| `GET /api/streams`       | Stream lengths and consumer groups                    |
| `GET /api/stats`         | Outbox status, stream message counts and stream names |
| `GET /api/subscriptions` | Subscription lag, pending, DLQ per handler            |
| `GET /metrics`           | Prometheus text exposition format                     |

## Key metrics

Monitor these metrics in production (available at `/metrics`). The two `protean_stream_*` gauges appear only when telemetry is disabled or the `opentelemetry-exporter-prometheus` package is not installed. With OpenTelemetry, the exporter names the operations gauge `protean_broker_ops_per_sec_per_second`. See [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md) for what each path emits.

| Metric                                  | Description                                 |
| --------------------------------------- | ------------------------------------------- |
| `protean_broker_up`                     | Broker health (1=up, 0=down)                |
| `protean_outbox_pending_count`          | Pending outbox messages, per domain         |
| `protean_stream_messages_total`         | Total messages across all streams           |
| `protean_stream_pending`                | In-flight (unacknowledged) messages         |
| `protean_broker_ops_per_sec`            | Broker operations per second                |
| `protean_broker_memory_bytes`           | Broker memory usage                         |
| `protean_subscription_consumer_lag`     | Per-subscription lag behind stream head     |
| `protean_subscription_pending_messages` | Per-subscription unacknowledged messages    |
| `protean_subscription_dlq_depth`        | Per-subscription dead letter queue depth    |
| `protean_projection_staleness_seconds`  | Per-projection seconds behind source events |

## Monitoring subscription lag

Check if subscriptions are falling behind from the CLI without starting the Observatory:

```
protean subscriptions status --domain=my_app
```

Or query the Observatory's REST API:

```
curl http://localhost:9000/api/subscriptions
```

For Prometheus alerting, use `protean_subscription_consumer_lag` to detect handlers that are falling behind:

```
# prometheus alert rule
groups:
  - name: protean
    rules:
      - alert: SubscriptionLagging
        expr: protean_subscription_consumer_lag > 100
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Subscription {{ $labels.handler }} is lagging"
```

See [`protean subscriptions`](https://docs.proteanhq.com/dev/reference/cli/runtime/subscriptions/index.md) for full CLI documentation.

## Monitoring projection staleness

Check whether read models are keeping up with their events, either from the CLI:

```
protean projection status --domain=my_app
```

or via the `protean_projection_staleness_seconds` metric. Alert when a projection stays behind:

```
# prometheus alert rule
groups:
  - name: protean
    rules:
      - alert: ProjectionStale
        expr: protean_projection_staleness_seconds > 60
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Projection {{ $labels.projection }} is stale"
```

See [`protean projection status`](https://docs.proteanhq.com/dev/reference/cli/data/projection/#protean-projection-status) for full CLI documentation.

## Prometheus scrape configuration

```
# prometheus.yml
scrape_configs:
  - job_name: 'protean'
    scrape_interval: 15s
    static_configs:
      - targets: ['localhost:9000']
```

For the full observability guide including trace events, SSE filtering, and zero-overhead design, see [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md).

For distributed tracing and APM integration with OpenTelemetry, see [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md).
