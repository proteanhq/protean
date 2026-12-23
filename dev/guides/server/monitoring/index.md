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

The [endpoint reference](https://docs.proteanhq.com/dev/reference/server/observability/#endpoints) lists every page, API route and stream, with their parameters. The Observatory has no authentication, so read [Security](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/#security) before you reach it from another machine.

## Key metrics

Scrape `/metrics` in production. The [metrics reference](https://docs.proteanhq.com/dev/reference/server/observability/#prometheus-metrics-get-metrics) lists every metric, and says which ones change when OpenTelemetry is on.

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
