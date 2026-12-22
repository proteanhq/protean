# Harden the server for production

Taking a Protean domain to production means a handful of operational steps:
raising connection pools, exposing Kubernetes health probes, enabling DLQ
maintenance, picking subscription profiles, emitting OpenTelemetry metrics,
and shutting down gracefully. For the
full catalogue of options, defaults, metric names, and profile values,
see the [Server Hardening reference](../../reference/server/hardening.md).

## Raise connection pool limits

The SQLAlchemy default pool settings (`pool_size = 5`, `max_overflow = 10`) are
sized for a single worker against a small database. Bump them before you
go live:

```toml
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"
pool_size = 10
max_overflow = 20
pool_recycle = 1800
```

Do the same for the Redis broker and cache so their `ConnectionPool`
scales with request volume:

```toml
[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"
max_connections = 50

[caches.default]
provider = "redis"
URI = "${REDIS_URL}"
max_connections = 50
```

Run `protean check` before deploying to catch misconfigurations.
`Domain.init()` reports a SQLAlchemy database configured below the production
pool size by logging a `LOW_POOL_SIZE` warning at startup. `protean check` does
not report it.

### Size the pool against your database's ceiling

Each worker owns its own pool, so the peak connection count is
`workers × (pool_size + max_overflow)`. With four engine workers and
the configuration above (`pool_size = 10`, `max_overflow = 20`):

```
4 × (10 + 20) = 120 connections
```

If the same database also serves an API tier with its own pool, add those
connections too. Compare the total against your database's `max_connections`
setting and leave headroom for admin sessions, migrations, and read replicas.
On PostgreSQL the default `max_connections` is `100`. Under-sizing the database
is the more common failure than under-sizing Protean's pool.

## Expose health probes to Kubernetes

### Async engine (`protean server`)

The engine embeds a lightweight HTTP server on port `8080` by default. The
server binds loopback (`127.0.0.1`), but a Kubernetes liveness/readiness check
connects over the pod network. To reach the probes from that check,
set `host = "0.0.0.0"`:

```toml
[server.health]
host = "0.0.0.0"
port = 8080
```

Running several engines on one host? Set a distinct `port` per domain, or
`port_auto_increment = true` to let each engine roll forward to the next
free port.

Wire the probes into your Deployment:

```yaml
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

`/livez` proves the event loop is responsive. `/readyz` inspects every
provider, broker, cache, and the event store, and returns `503` when any
component is unhealthy or the engine is shutting down.

### FastAPI apps

Mount Protean's health-probe router on your API process:

```python
--8<-- "guides/server/hardening/001/domain.py:imports"
--8<-- "guides/server/hardening/001/domain.py:health"
```

The router exposes the same `/healthz`, `/livez`, and `/readyz` paths
with the same readiness semantics as the engine server.

## Keep the DLQ under control

By default, messages that exhaust their retries pile up in
`{stream}:dlq` forever. Enable the maintenance task to trim old entries
and alert when a queue grows:

```toml
[server.dlq]
enabled = true
retention_hours = 168          # Keep 7 days of history
alert_threshold = 100          # Warn when depth hits 100
alert_callback = "myapp.alerts.on_dlq_alert"
```

The alert callback runs inside the engine; keep it cheap and
non-blocking (page the on-call rotation, post to Slack, open a
ticket). Time-based trimming works on the inline and Redis Streams
brokers.

A minimal Slack webhook alert:

```python
--8<-- "guides/server/hardening/002/domain.py:imports"
--8<-- "guides/server/hardening/002/domain.py:alert"
```

The callback fires once per maintenance cycle while the threshold is breached.
Any exception it raises is caught and logged. A broken alert handler will not
stall the engine.

When a subscription needs different SLAs, override retention or alerting per
handler, for example for an auditing handler that must keep 30 days
of failures:

```python
--8<-- "guides/server/hardening/003/domain.py:imports"
--8<-- "guides/server/hardening/003/domain.py:order"
--8<-- "guides/server/hardening/003/domain.py:audit"
```

!!! warning "Known issue: per-handler DLQ overrides have no effect yet"
    Protean builds a subscription config for each handler, and that config does
    not carry `dlq_retention_hours` or `dlq_alert_threshold`. As a result, the
    engine applies the `[server.dlq]` values to every handler. The dead-letter
    queue also needs a stream subscription. A handler with no profile, like
    `AuditHandler` above, uses `server.default_subscription_type`. That is
    `"event_store"` unless you change it. An event store subscription has no
    `{stream}:dlq` stream and records exhausted positions in its `failed-*`
    stream instead. [`protean eventstore dlq`](../../reference/cli/data/eventstore-dlq.md)
    lists and clears them.

For discovery, inspection, and replay of individual DLQ messages, see
[Dead Letter Queues](./dead-letter-queues.md).

## Pick a subscription profile

Every handler resolves to a `SubscriptionConfig` at startup. Pick a
profile that matches its workload instead of tuning fields one at a
time:

```python
--8<-- "guides/server/hardening/003/domain.py:profile-imports"
--8<-- "guides/server/hardening/003/domain.py:profile"
```

Override individual fields without abandoning the profile:

```python
--8<-- "guides/server/hardening/003/domain.py:override"
```

## Emit OpenTelemetry metrics

Install the telemetry extra and enable it in `domain.toml`:

```bash
pip install "protean[telemetry]"
```

```toml
[telemetry]
enabled = true
exporter = "otlp"
endpoint = "http://otel-collector:4317"
service_name = "my-service"
```

The engine emits per-subscription counters and histograms
(`protean.subscription.messages_processed`,
`protean.subscription.processing_duration`, …), DLQ maintenance
counters (`protean.dlq.trimmed`, `protean.dlq.alerts`), and engine
gauges (`protean.engine.up`, `protean.engine.uptime_seconds`, …)
directly through the OTLP exporter.

Connection-pool and backpressure gauges
(`protean.db.pool_*`, `protean.broker.pool_active_connections`,
`protean.subscription.consumer_lag`) are lazily registered on the
Observatory's `/metrics` endpoint. Scrape it with Prometheus
alongside your OTLP exporter, see [Monitoring](./monitoring.md).

Every metric is a no-op when `opentelemetry-api` is not installed.

## Shut down gracefully

On `SIGINT`, `SIGTERM`, or `SIGHUP`, `protean server` stops the health server
and signals every subscription and outbox processor to stop. It then waits for
in-flight handlers to finish (up to [`server.drain_timeout`](../../reference/server/hardening.md#serverdrain_timeout),
10 seconds by default) and closes the event store, brokers, caches, and
providers in reverse initialisation order. During the drain window, a
subscription keeps handling the messages of any batch it started before the
signal. A partitioned subscription (`sequential_by`) is the exception: it
cancels its partition workers when the signal arrives. If the window ends
first, the rest of the batch stays pending in Redis, and a later start claims
it after [`server.reclaim_idle_seconds`](../../reference/server/hardening.md#serverreclaim_idle_seconds),
120 seconds by default. Send `SIGTERM` and give the pod a
`terminationGracePeriodSeconds` of at least `15`, long enough for the drain and close steps to complete:

```yaml
spec:
  terminationGracePeriodSeconds: 30
  containers:
  - name: server
    lifecycle:
      preStop:
        exec:
          command: ["sleep", "5"]  # Let the load balancer drain
```

When you create and tear down domains from test or tooling code, call
`domain.close()` yourself:

```python
--8<-- "guides/server/hardening/004/domain.py:close"
```

Custom adapters inherit a no-op `close()`. When your adapter holds sockets,
file handles, or background threads, override `close()`.

## See also

- [Server Hardening reference](../../reference/server/hardening.md): Every option, default, and metric catalogued.
- [Production Deployment](./production-deployment.md): Process management, Docker, and Kubernetes manifests.
- [Error Handling](./error-handling.md): Retry flow per subscription type and version-conflict auto-retry.
- [Dead Letter Queues](./dead-letter-queues.md): Inspect, replay, and purge DLQ entries.
- [OpenTelemetry Integration](./opentelemetry.md): Exporter setup, TraceParent propagation, and the full span catalogue.
