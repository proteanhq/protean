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

`TimeoutStopSec=30` gives the engine up to 30 seconds to shut down before systemd escalates to `SIGKILL`. In that time the engine drains in-flight handlers for up to [`server.drain_timeout`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverdrain_timeout) and closes its connections. If you raise `server.drain_timeout` above 25, raise `TimeoutStopSec` above the drain window plus 5 seconds too. When a worker stops, the messages it read and did not handle stay pending in Redis until a later start claims them. See [`server.reclaim_idle_seconds`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverreclaim_idle_seconds) and [Shut down gracefully](https://docs.proteanhq.com/dev/guides/server/hardening/#shut-down-gracefully). A partitioned subscription ([`sequential_by`](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md)) does not wait for a later start: the partition's next lease owner claims its pending messages.

To run several workers under one unit, add `--workers` to the command. Raise `TimeoutStopSec` above the time the Supervisor waits for its workers, which is at least 30 seconds (see [`server.drain_timeout`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverdrain_timeout)):

```
# fragment
ExecStart=/app/.venv/bin/protean server --domain=my_domain --workers 4
TimeoutStopSec=45
```

## Docker

The built-in health server binds the loopback interface, so a probe from outside the container cannot reach it (see [`[server.health]`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverhealth) for the address and port). Set `host = "0.0.0.0"` under `[server.health]` in `domain.toml` to bind it to every interface:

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

The engine embeds a health server that the kubelet's probes cannot reach on the loopback interface, so set `host = "0.0.0.0"` under `[server.health]` as in the [Docker](#docker) section:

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

`replicas: 3` runs three independent server processes. A domain with an event-store subscription cannot run that way. See [Scaling Considerations](#scaling-considerations).

### Several workers in one pod

Each pod can run a Supervisor with several workers. This variant of the Deployment above has two pods with four workers each, so eight workers in total. The fields it does not show stay the same:

```
# fragment
spec:
  replicas: 2
  template:
    spec:
      terminationGracePeriodSeconds: 45
      containers:
      - name: server
        command: ["protean", "server", "--domain=my_domain", "--workers", "4"]
        resources:
          requests:
            memory: "512Mi"
            cpu: "1000m"
          limits:
            memory: "1Gi"
            cpu: "2000m"
```

Every worker process has its own health server, and the workers share the pod's network. Set `port_auto_increment = true` under `[server.health]` so that each worker binds its own port. The probes above then reach only the worker that holds port `8080`. See [Multi-Worker Mode](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md) for how the workers share the work.

### FastAPI apps

API pods serving HTTP traffic should mount the equivalent router on their FastAPI app:

```
from fastapi import FastAPI

from protean import Domain
from protean.integrations.fastapi.health import create_health_router

domain = Domain(name="OrdersApi")
app = FastAPI()
app.include_router(create_health_router(domain))
```

Point the probes at the same ports your API already exposes, no separate health server is needed.

## Scaling Considerations

**StreamSubscription** supports horizontal scaling:

- Multiple server instances can run concurrently
- Messages are distributed across consumers via Redis consumer groups
- Each message goes to one consumer in the group at a time. When a worker stops before it acknowledges a message, the message stays pending. A worker that starts later claims it once it has stayed pending for `server.reclaim_idle_seconds`, and delivers it again, so a handler can see a message twice. Claiming happens only at startup: a message still under the threshold when a worker starts waits for the next start. A partitioned subscription (`sequential_by`) is the exception: the partition's next lease owner claims its pending messages, with no threshold.

**EventStoreSubscription** is single-writer:

- A domain with any event-store subscription must run as exactly one process in the whole cluster: `replicas: 1` and a single worker. A second process handles every event again. `protean server` detects this only among its own `--workers`, never across containers or hosts.
- To scale event handlers, projectors and process managers horizontally, switch them to stream subscriptions (`subscription_type = "stream"`).
- To scale a command handler that runs asynchronous commands, set `default_subscription_type = "stream"` for the domain. That setting turns on the outbox, which publishes the commands to the broker. Without it, a stream subscription never receives them. A synchronous command runs in the calling process, whichever subscription its handler has.

See [the event-store single-writer boundary](https://docs.proteanhq.com/dev/reference/cli/runtime/server/#multiple-workers-and-the-event-store-single-writer-boundary) for the check that `--workers` makes and the flag that overrides it.

For connection pool sizing across workers, DLQ retention, and OTEL metric emission, follow the full production checklist in [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/index.md).
