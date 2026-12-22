# Harden the server for production

Taking a Protean domain to production means a handful of operational steps: raising connection pools, exposing Kubernetes health probes, enabling DLQ maintenance, picking subscription profiles, emitting OpenTelemetry metrics, and shutting down gracefully. For the full catalogue of options, defaults, metric names, and profile values, see the [Server Hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md).

## Raise connection pool limits

The SQLAlchemy default pool settings (`pool_size = 5`, `max_overflow = 10`) are sized for a single worker against a small database. Bump them before you go live:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"
pool_size = 10
max_overflow = 20
pool_recycle = 1800
```

Do the same for the Redis broker and cache so their `ConnectionPool` scales with request volume:

```
[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"
max_connections = 50

[caches.default]
provider = "redis"
URI = "${REDIS_URL}"
max_connections = 50
```

Run `protean check` before deploying to catch misconfigurations. `Domain.init()` reports a SQLAlchemy database configured below the production pool size by logging a `LOW_POOL_SIZE` warning at startup. `protean check` does not report it.

### Size the pool against your database's ceiling

Each worker owns its own pool, so the peak connection count is `workers × (pool_size + max_overflow)`. With four engine workers and the configuration above (`pool_size = 10`, `max_overflow = 20`):

```
4 × (10 + 20) = 120 connections
```

If the same database also serves an API tier with its own pool, add those connections too. Compare the total against your database's `max_connections` setting and leave headroom for admin sessions, migrations, and read replicas. On PostgreSQL the default `max_connections` is `100`. Under-sizing the database is the more common failure than under-sizing Protean's pool.

## Expose health probes to Kubernetes

### Async engine (`protean server`)

The engine embeds a lightweight HTTP server on port `8080` by default. The server binds loopback (`127.0.0.1`), but a Kubernetes liveness/readiness check connects over the pod network. To reach the probes from that check, set `host = "0.0.0.0"`:

```
[server.health]
host = "0.0.0.0"
port = 8080
```

Running several engines on one host? Set a distinct `port` per domain, or `port_auto_increment = true` to let each engine roll forward to the next free port.

Wire the probes into your Deployment:

```
containers:
- name: server
  image: my-app:latest
  command: ["protean", "server", "--domain=my_domain"]
  ports:
  - containerPort: 8080
    name: health
  livenessProbe:
    httpGet: { path: /livez, port: health }
    periodSeconds: 10
  readinessProbe:
    httpGet: { path: /readyz, port: health }
    periodSeconds: 5
```

`/livez` proves the event loop is responsive. `/readyz` inspects every provider, broker, cache, and the event store, and returns `503` when any component is unhealthy or the engine is shutting down.

### FastAPI apps

Mount Protean's health-probe router on your API process:

```
from fastapi import FastAPI

from protean import Domain
from protean.integrations.fastapi.health import create_health_router

app = FastAPI()
app.include_router(create_health_router(domain))
```

The router exposes the same `/healthz`, `/livez`, and `/readyz` paths with the same readiness semantics as the engine server.

## Keep the DLQ under control

By default, messages that exhaust their retries pile up in `{stream}:dlq` forever. Enable the maintenance task to trim old entries and alert when a queue grows:

```
[server.dlq]
enabled = true
retention_hours = 168          # Keep 7 days of history
alert_threshold = 100          # Warn when depth hits 100
alert_callback = "myapp.alerts.on_dlq_alert"
```

The alert callback runs inside the engine; keep it cheap and non-blocking (page the on-call rotation, post to Slack, open a ticket). Time-based trimming works on the inline and Redis Streams brokers.

A minimal Slack webhook alert:

```
import logging
import os

import httpx

logger = logging.getLogger(__name__)
_SLACK_WEBHOOK = os.environ.get("SLACK_DLQ_WEBHOOK")


def on_dlq_alert(dlq_stream: str, depth: int, threshold: int) -> None:
    """Post a Slack message when a DLQ crosses its depth threshold."""
    if not _SLACK_WEBHOOK:
        logger.warning(
            "DLQ alert: %s depth=%d threshold=%d", dlq_stream, depth, threshold
        )
        return

    try:
        response = httpx.post(
            _SLACK_WEBHOOK,
            json={
                "text": (
                    f":warning: DLQ `{dlq_stream}` has {depth} messages "
                    f"(threshold {threshold}). Investigate before replaying."
                )
            },
            timeout=2.0,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("Failed to post DLQ alert to Slack")
```

The callback fires once per maintenance cycle while the threshold is breached. Any exception it raises is caught and logged. A broken alert handler will not stall the engine.

When a subscription needs different SLAs, override retention or alerting per handler, for example for an auditing handler that must keep 30 days of failures:

```
from protean.fields import String

class Order(Aggregate):
    status = String(default="PLACED")


class AuditHandler(
    EventHandler,
    part_of=Order,
    subscription_config={
        "dlq_retention_hours": 720,
        "dlq_alert_threshold": 10,
    },
): ...
```

Known issue: per-handler DLQ overrides have no effect yet

Protean builds a subscription config for each handler, and that config does not carry `dlq_retention_hours` or `dlq_alert_threshold`. As a result, the engine applies the `[server.dlq]` values to every handler. The dead-letter queue also needs a stream subscription. A handler with no profile, like `AuditHandler` above, uses `server.default_subscription_type`. That is `"event_store"` unless you change it. An event store subscription has no `{stream}:dlq` stream and records exhausted positions in its `failed-*` stream instead. [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md) lists and clears them.

For discovery, inspection, and replay of individual DLQ messages, see [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md).

## Pick a subscription profile

Every handler resolves to a `SubscriptionConfig` at startup. Pick a profile that matches its workload instead of tuning fields one at a time:

```
from protean.server.subscription.profiles import SubscriptionProfile

class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
): ...
```

Override individual fields without abandoning the profile:

```
class BulkOrderHandler(
    EventHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
    subscription_config={"messages_per_tick": 50},
): ...
```

## Emit OpenTelemetry metrics

Install the telemetry extra and enable it in `domain.toml`:

```
pip install "protean[telemetry]"
```

```
[telemetry]
enabled = true
exporter = "otlp"
endpoint = "http://otel-collector:4317"
service_name = "my-service"
```

The engine emits per-subscription counters and histograms (`protean.subscription.messages_processed`, `protean.subscription.processing_duration`, …), DLQ maintenance counters (`protean.dlq.trimmed`, `protean.dlq.alerts`), and engine gauges (`protean.engine.up`, `protean.engine.uptime_seconds`, …) directly through the OTLP exporter.

Connection-pool and backpressure gauges (`protean.db.pool_*`, `protean.broker.pool_active_connections`, `protean.subscription.consumer_lag`) are lazily registered on the Observatory's `/metrics` endpoint. Scrape it with Prometheus alongside your OTLP exporter, see [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md).

Every metric is a no-op when `opentelemetry-api` is not installed.

## Shut down gracefully

On `SIGINT`, `SIGTERM`, or `SIGHUP`, `protean server` stops the health server and signals every subscription and outbox processor to stop. It then waits for in-flight handlers to finish (up to [`server.drain_timeout`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverdrain_timeout), 10 seconds by default) and closes the event store, brokers, caches, and providers in reverse initialisation order. During the drain window, a subscription keeps handling the messages of any batch it started before the signal. A partitioned subscription (`sequential_by`) is the exception: it cancels its partition workers when the signal arrives. If the window ends first, the rest of the batch stays pending in Redis, and a later start claims it after [`server.reclaim_idle_seconds`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverreclaim_idle_seconds), 120 seconds by default. Send `SIGTERM` and give the pod a `terminationGracePeriodSeconds` of at least `15`, long enough for the drain and close steps to complete:

```
spec:
  terminationGracePeriodSeconds: 30
  containers:
  - name: server
    lifecycle:
      preStop:
        exec:
          command: ["sleep", "5"]  # Let the load balancer drain
```

When you create and tear down domains from test or tooling code, call `domain.close()` yourself:

```
def run_tool():
    try:
        with domain.domain_context():
            do_the_work()
    finally:
        domain.close()
```

Custom adapters inherit a no-op `close()`. When your adapter holds sockets, file handles, or background threads, override `close()`.

## See also

- [Server Hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md): Every option, default, and metric catalogued.
- [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md): Process management, Docker, and Kubernetes manifests.
- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md): Retry flow per subscription type and version-conflict auto-retry.
- [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md): Inspect, replay, and purge DLQ entries.
- [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md): Exporter setup, TraceParent propagation, and the full span catalogue.
