# Harden the server for production

Taking a Protean domain to production means a handful of operational steps: raising connection pools, exposing Kubernetes health probes, enabling DLQ maintenance, picking subscription profiles, emitting OpenTelemetry metrics, and shutting down gracefully. The [Server Hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md) lists the options, defaults and metric names, and links to the subscription profiles and the DLQ settings.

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

Run `protean check` before deploying to catch misconfigurations. `Domain.init()` reports a SQLAlchemy database configured below the production pool size by logging a `LOW_POOL_SIZE` warning at startup, unless `PROTEAN_ENV` is `development`, `test` or `testing`. `protean check` does not report it.

### Size the pool against your database's ceiling

Each worker owns its own pool, so the peak connection count is `workers × (pool_size + max_overflow)`. With four engine workers and the configuration above (`pool_size = 10`, `max_overflow = 20`):

```
4 × (10 + 20) = 120 connections
```

If the same database also serves an API tier with its own pool, add those connections too. Compare the total against your database's `max_connections` setting and leave headroom for admin sessions, migrations, and read replicas. On PostgreSQL the default `max_connections` is `100`. Under-sizing the database is the more common failure than under-sizing Protean's pool.

## Expose health probes to Kubernetes

### Async engine (`protean server`)

The engine embeds a lightweight HTTP server. Until you set [`host`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverhealth), the server accepts local connections only, and a Kubernetes liveness/readiness check connects over the pod network. To reach the probes from that check, set `host = "0.0.0.0"`:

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

domain = Domain(name="Orders")
app = FastAPI()
app.include_router(create_health_router(domain))
```

The router exposes the same `/healthz`, `/livez`, and `/readyz` paths with the same readiness semantics as the engine server.

## Keep the DLQ under control

Messages that exhaust their retries stay in `{stream}:dlq` until something removes them. Turn on the DLQ maintenance task, which trims old entries and warns when a queue grows:

```
[server.dlq]
enabled = true
alert_callback = "myapp.alerts.page_oncall"
```

The task needs a broker that supports dead-letter queues, such as the inline or Redis Streams broker. When no configured broker supports them, the engine raises `ConfigurationError` at startup.

See [Trim old entries and alert on depth](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#trim-old-entries-and-alert-on-depth) for the retention and threshold settings, the callback, and the overrides for one handler.

## Pick a subscription profile

Every handler resolves to a `SubscriptionConfig` at startup. Pick a profile that matches its workload instead of tuning fields one at a time:

```
from protean.server.subscription.profiles import SubscriptionProfile

class Order(Aggregate): ...


class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
): ...
```

The `production` profile selects a stream subscription. A stream subscription reads what the [outbox](https://docs.proteanhq.com/dev/guides/server/outbox/index.md) publishes, so turn the outbox on:

```
domain.config["outbox"]["enabled"] = True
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

On `SIGINT`, `SIGTERM`, or `SIGHUP`, `protean server` stops taking new messages, waits for in-flight handlers to finish, and closes its connections. The wait is at most [`server.drain_timeout`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverdrain_timeout). Redis messages left unhandled when it ends go to a later start, once they pass [`server.reclaim_idle_seconds`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverreclaim_idle_seconds). A partitioned subscription ([`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md)) does not wait for that threshold: the partition's next lease owner claims its pending messages. See the [shutdown sequence](https://docs.proteanhq.com/dev/reference/server/hardening/#shutdown-sequence) for each step.

Send `SIGTERM`, and give the pod a `terminationGracePeriodSeconds` longer than the drain window plus the time to close:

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
def do_the_work() -> None: ...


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
