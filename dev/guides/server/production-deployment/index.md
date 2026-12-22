# Production Deployment

Deploying the Protean server in production comes down to four things: process management, containerization, how you scale, and health checks.

For basic server usage, see [Run the Server](https://docs.proteanhq.com/dev/guides/server/index.md). For the full production checklist, pool sizing, DLQ maintenance, subscription profiles, OTEL metrics, and graceful shutdown, see [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/index.md).

## Process Management

Use a process manager like systemd, supervisord, or Docker. Send `SIGTERM` to trigger graceful shutdown and give the process at least 15 seconds to drain in-flight handlers:

```
# /etc/systemd/system/protean-server.service
[Unit]
Description=Protean Message Server
After=network.target

[Service]
Type=simple
User=app
WorkingDirectory=/app
Environment=PROTEAN_ENV=production
ExecStart=/app/.venv/bin/protean server --domain=my_domain
Restart=always
RestartSec=5
KillSignal=SIGTERM
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
```

`TimeoutStopSec=30` gives the engine up to 30 seconds to shut down before systemd escalates to `SIGKILL`. In that time the engine stops subscriptions, drains in-flight handlers (for `server.drain_timeout`, 10 seconds by default), and closes providers, brokers, caches, and the event store. If you raise `server.drain_timeout` above 25, raise `TimeoutStopSec` above the drain window plus 5 seconds too. When a worker stops, the messages it read and did not handle stay pending in Redis. When the server starts again, it claims the pending messages last delivered at least [`server.reclaim_idle_seconds`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverreclaim_idle_seconds) (120 seconds by default) earlier and leaves the rest for a later start. A partitioned subscription (`sequential_by`) does not wait for this threshold: the partition's next owner claims its pending messages through the lease handover. See [Shut down gracefully](https://docs.proteanhq.com/dev/guides/server/hardening/#shut-down-gracefully).

## Docker

The built-in health server listens on `127.0.0.1:8080` by default, so a probe from outside the container cannot reach it. Set `host = "0.0.0.0"` under `[server.health]` in `domain.toml` to bind it to every interface:

```
[server.health]
host = "0.0.0.0"   # the default, 127.0.0.1, accepts probes from this host only
```

`POST /drainz` on the health server takes no authentication, so any client that reaches the port can drain the worker. Keep the port inside the cluster network. See [Draining](https://docs.proteanhq.com/dev/reference/server/hardening/#draining-post-drainz).

Then expose port `8080` so the orchestrator can reach the health server:

```
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app
COPY . .
RUN uv sync

ENV PROTEAN_ENV=production
EXPOSE 8080
CMD ["uv", "run", "protean", "server", "--domain=my_domain"]
```

Docker sends `SIGTERM` by default and waits for `--stop-timeout` (default 10s). Raise it for heavier workloads:

```
docker run --stop-timeout 30 my-app:latest
```

## Kubernetes

The engine embeds a health server on port `8080` by default. It binds `127.0.0.1`, where the kubelet's probes cannot reach it, so set `host = "0.0.0.0"` under `[server.health]` as in the [Docker](#docker) section:

```
[server.health]
host = "0.0.0.0"   # the default, 127.0.0.1, accepts probes from this host only
```

Wire `livenessProbe` and `readinessProbe` to `/livez` and `/readyz`, and set `terminationGracePeriodSeconds` long enough for the shutdown sequence to complete:

```
apiVersion: apps/v1
kind: Deployment
metadata:
  name: protean-server
spec:
  replicas: 3
  selector:
    matchLabels:
      app: protean-server
  template:
    metadata:
      labels:
        app: protean-server
    spec:
      terminationGracePeriodSeconds: 30
      containers:
      - name: server
        image: my-app:latest
        command: ["protean", "server", "--domain=my_domain"]
        env:
        - name: PROTEAN_ENV
          value: "production"
        ports:
        - name: health
          containerPort: 8080
        livenessProbe:
          httpGet: { path: /livez, port: health }
          periodSeconds: 10
          failureThreshold: 3
        readinessProbe:
          httpGet: { path: /readyz, port: health }
          periodSeconds: 5
          failureThreshold: 2
        lifecycle:
          preStop:
            exec:
              command: ["sleep", "5"]
        resources:
          requests:
            memory: "256Mi"
            cpu: "250m"
          limits:
            memory: "512Mi"
            cpu: "500m"
```

The `preStop` hook gives the service mesh or load balancer a moment to drain connections before the engine starts shutting down. For the full probe reference (response bodies, status codes, and how to move the port) see [Server Hardening reference](https://docs.proteanhq.com/dev/reference/server/hardening/#health-checks).

`replicas: 3` is only safe for stream/broker-backed domains

The `replicas: 3` above runs three independent server processes against the same event store. Three replicas are safe for stream subscriptions and cluster-aware brokers. But in a domain with any **event-store** subscription, the replicas would double-process every event, and the per-process `--workers` guard cannot catch it. Set `replicas: 1` for such domains. See [Scaling Considerations](#scaling-considerations) below.

### FastAPI apps

API pods serving HTTP traffic should mount the equivalent router on their FastAPI app:

```
from fastapi import FastAPI

from protean import Domain
from protean.integrations.fastapi.health import create_health_router

app = FastAPI()
app.include_router(create_health_router(domain))
```

Point the probes at the same ports your API already exposes, no separate health server is needed.

## Scaling Considerations

**StreamSubscription** supports horizontal scaling:

- Multiple server instances can run concurrently
- Messages are distributed across consumers via Redis consumer groups
- Each message goes to one consumer in the group at a time. When a worker stops before it acknowledges a message, the message stays pending. A worker that starts later claims it once it has stayed pending for `server.reclaim_idle_seconds`, and delivers it again, so a handler can see a message twice. Claiming happens only at startup: a message still under the threshold when a worker starts waits for the next start.

**EventStoreSubscription** is single-writer:

- It reads directly from the event store with no cluster-wide ownership, so every worker reading a stream processes the same events.
- Because of this, `protean server --workers N` refuses to start with more than one worker when any handler resolves to an event-store subscription. The error names the handlers that resolve to event-store subscriptions. It offers three options: run a single worker, switch those handlers to stream subscriptions (`subscription_type = "stream"`), or pass `--allow-event-store-multiworker` to override the check (you accept that events will be double-processed).
- Use it for a single worker, or for projections where idempotency is guaranteed; consider StreamSubscription for scalable workloads.

The single-writer guard is per-process, not cluster-wide

The `--workers` guard only sees the workers inside one `protean server` process. It **cannot** detect a second `protean server` running elsewhere. If you run two processes, two containers, or two Kubernetes replicas against the same event store, each with the default `--workers 1`, the guard does not stop them. The processes then double-process every event-store subscription, the same as `--workers 2` would.

Protean plans cluster-wide ownership (a database-backed lease) for a future release. Until that release, a domain with any event-store subscription must run as **exactly one process for the whole cluster**: `replicas: 1`, a single worker, no horizontal scaling. To scale horizontally, move the handlers that use event-store subscriptions to stream subscriptions (`subscription_type = "stream"`), which coordinate across processes via Redis consumer groups. The Kubernetes example above (`replicas: 3`) is safe only for stream/broker-backed domains; set `replicas: 1` for any domain that keeps event-store subscriptions.

For connection pool sizing across workers, DLQ retention, and OTEL metric emission, follow the full production checklist in [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/index.md).
