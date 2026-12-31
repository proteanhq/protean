# Monitoring

Protean includes a built-in monitoring server called the **Observatory** that
provides real-time visibility into the message processing pipeline.

For basic server usage, see [Run the Server](./index.md). For production
deployment patterns, see [Production Deployment](./production-deployment.md).

## Protean Observatory

Start the Observatory alongside your engine to get a dashboard, REST API,
SSE stream, and Prometheus metrics endpoint:

```python
--8<-- "guides/server/monitoring/001/domain.py:observatory"
```

Or start it from the command line:

```bash
protean observatory --domain=my_app --port=9000
```

The [`protean observatory` reference](../../reference/cli/runtime/observatory.md)
lists every option.

The [endpoint reference](../../reference/server/observability.md#endpoints)
lists every page, API route and stream, with their parameters. The Observatory
has no authentication, so read
[Security](../../reference/cli/runtime/observatory.md#security) before you
reach it from another machine.

## Key metrics

Scrape `/metrics` in production. The
[metrics reference](../../reference/server/observability.md#prometheus-metrics-get-metrics)
lists every metric, and says which ones change when OpenTelemetry is on.

## Monitoring subscription lag

Check if subscriptions are falling behind from the CLI without starting the
Observatory:

```bash
protean subscriptions status --domain=my_app
```

Or query the Observatory's REST API:

```bash
curl http://localhost:9000/api/subscriptions
```

When the `default` broker is Redis, a stream subscription can read `unknown`
before the server has created its consumer group. Start the server once before
you treat `unknown` as a fault. With any other `default` broker, a stream
subscription always reads `unknown`.

For Prometheus alerting, use `protean_subscription_consumer_lag` to detect handlers
that are falling behind:

```yaml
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

See [`protean subscriptions`](../../reference/cli/runtime/subscriptions.md)
for full CLI documentation.

## Monitoring dead-letter queues

Alert when a dead-letter queue holds a message:

```yaml
# prometheus alert rule
groups:
  - name: protean
    rules:
      - alert: DeadLetterQueueNotEmpty
        expr: protean_subscription_dlq_depth{type!="outbox"} > 0
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Stream {{ $labels.stream }} has dead-lettered messages"
```

The expression leaves out the `OutboxProcessor` rows. Their count is the number
of outbox messages with the status `failed` or `abandoned`, which are in no
dead-letter queue.

For a stream subscription, Protean counts the messages per stream. Every
handler on the stream shows the same count, so one failed message can raise
several alerts. To find the handler that failed, pass the DLQ ID to
[`protean dlq inspect`](./dead-letter-queues.md#inspect-a-failure) and read the
`Consumer Group` line. It names the handler class. All command handlers of a
stream category share one group, `protean.server.engine.Commands:<category>`.
For a failed command, read the command type in the payload.

For an event-store subscription, the count is the number of positions that used
up their retries. List them with
[`protean eventstore dlq list`](./dead-letter-queues.md#fix-and-replay-an-event-store-position).

## Monitoring projection staleness

Check whether read models are keeping up with their events, either from the CLI:

```bash
protean projection status --domain=my_app
```

or via the `protean_projection_staleness_seconds` metric. Alert when a
projection stays behind:

```yaml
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

See [`protean projection status`](../../reference/cli/data/projection.md#protean-projection-status)
for full CLI documentation.

## Prometheus scrape configuration

```yaml
# prometheus.yml
scrape_configs:
  - job_name: 'protean'
    scrape_interval: 15s
    static_configs:
      - targets: ['localhost:9000']
```

For the full observability guide including trace events, SSE filtering, and
zero-overhead design, see [Observability](../../reference/server/observability.md).

For distributed tracing and APM integration with OpenTelemetry, see
[OpenTelemetry Integration](./opentelemetry.md).
