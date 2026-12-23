# Run the Server

Protean's async processing server is the background process that runs event handlers, command handlers, and projectors. Here is how to start it, configure it, and operate it.

For the conceptual architecture behind the server, see [Async Processing](https://docs.proteanhq.com/dev/concepts/async-processing/index.md).

## CLI Command

Start the server using the `protean server` command:

```
protean server [OPTIONS]
```

### Options

| Option        | Description                                             | Default                 |
| ------------- | ------------------------------------------------------- | ----------------------- |
| `--domain`    | Path to domain module                                   | `.` (current directory) |
| `--test-mode` | Run in test mode                                        | `False`                 |
| `--workers`   | Number of worker processes                              | `1`                     |
| `--reload`    | Auto-reload on Python source changes (development only) | `False`                 |
| `--help`      | Show help message                                       |                         |

## Database Setup

Before starting the server, ensure your database tables are created:

```
# Create all tables (aggregates, entities, projections, outbox)
protean db setup --domain=my_domain

# Create the migrations folder of the default provider
protean db init --domain=my_domain

# Write a migration for the model's changes, then apply it
protean db migrate -m "add price" --domain=my_domain
protean db upgrade --domain=my_domain

# Report the tables that differ from the table definitions
protean db check --domain=my_domain

# Drop the domain's tables (requires confirmation)
protean db drop --domain=my_domain
protean db drop --domain=my_domain --yes  # Skip confirmation

# Delete all data, preserving schema (requires confirmation)
protean db truncate --domain=my_domain
protean db truncate --domain=my_domain --yes  # Skip confirmation
```

See [Database Commands](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md) for the full reference.

## Basic Usage

### Starting the Server

```
# Start with domain in current directory
protean server

# Start with specific domain path
protean server --domain=src/my_domain

# Start with module path
protean server --domain=my_package.my_domain

# Start with specific instance
protean server --domain=my_domain:custom_domain
```

### Multiple Workers

Run multiple Engine processes from a single command using `--workers`:

```
# Start 4 worker processes
protean server --domain=my_domain --workers 4
```

Multi-worker mode requires stream subscriptions so that Redis consumer groups can distribute messages across workers. Set this in your `domain.toml`:

```
[server]
default_subscription_type = "stream"
```

See [Configuration Reference](https://docs.proteanhq.com/dev/reference/configuration/#server) for the full list of server options.

Workers coordinate through Redis consumer groups (for stream message distribution) and database-level locking (for outbox processing). No IPC or shared memory is needed between workers.

For the full multi-worker guide including architecture, coordination details, and deployment patterns, see [Multi-Worker Mode](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md).

### Domain Discovery

The server discovers your domain in this order:

1. **Environment variable**: `PROTEAN_DOMAIN` if set
1. **--domain parameter**: Path or module specified
1. **Current directory**: Looks for a `domain` or `subdomain` package or `.py` file, then for `src/*/domain.py` or `src/*/subdomain.py`. More than one `src/*/domain.py`, or more than one `src/*/subdomain.py` when there is no `src/*/domain.py`, is an error that asks for `--domain`. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md).

Within a module, the server looks for:

1. Variable named `domain` or `subdomain`
1. Any variable that is a `Domain` instance
1. Raises error if multiple instances found

### Debug Mode

Enable verbose logging for troubleshooting with the global `--log-level DEBUG` flag:

```
protean --log-level DEBUG server --domain=my_domain
```

Debug logging includes:

- Subscription registration details
- Message processing events
- Position updates
- Configuration resolution

### Hot Reload in Development

Pass `--reload` to watch the working directory and restart the Engine on every Python source change:

```
pip install "protean[dev]"
protean server --domain=my_domain --reload
```

An outer process watches the working directory with [`watchfiles`](https://watchfiles.helpmanual.io/) and replaces the inner Engine worker when sources change. It uses `watchfiles.PythonFilter` to skip `.pyc`, `__pycache__`, `.venv`, and `node_modules`, and it also excludes the `.protean/` cache directory. `--reload` requires the `dev` extra (`pip install "protean[dev]"`) and is incompatible with `--workers > 1`.

Never enable `--reload` in production

Hot reload spawns a second Python process and restarts unconditionally on file changes. It is a development ergonomics feature, not a deployment strategy.

### Test Mode

Test mode processes available messages and exits, useful for integration tests:

```
protean server --domain=my_domain --test-mode
```

In test mode, the server:

1. Starts all subscriptions and processors
1. Processes messages, including the ones handlers raise along the way
1. Shuts down as soon as no subscription finds more work, or after about a second if some subscription keeps finding work. A partitioned stream subscription cannot report that it is idle, so with one present the server always waits the full second. The server does not wait for a broker to redeliver a nacked message.

For examples of using test mode in your test suite, see [Integration Tests](https://docs.proteanhq.com/dev/guides/testing/integration-tests/index.md).

## Programmatic Usage

You can also start the engine programmatically. Here `domain` is your `Domain` object:

```
from protean.server import Engine


def serve():
    # Create and run the engine
    engine = Engine(domain)
    engine.run()  # Blocking call
```

### With Custom Options

```
def serve_with_debug_logging():
    engine = Engine(
        domain,
        test_mode=False,
        debug=True,
    )
    engine.run()
```

## Signal Handling

The server handles shutdown signals gracefully:

| Signal            | Behavior          |
| ----------------- | ----------------- |
| `SIGINT` (Ctrl+C) | Graceful shutdown |
| `SIGTERM`         | Graceful shutdown |
| `SIGHUP`          | Graceful shutdown |

During graceful shutdown the engine runs these steps in order:

1. Stop the health server, so readiness probes fail.
1. Stop every subscription and outbox processor from taking new messages.
1. Wait up to [`drain_timeout`](https://docs.proteanhq.com/dev/reference/server/hardening/#serverdrain_timeout) seconds (10 by default) for in-flight handlers, then cancel the rest.
1. Write each event-store subscription's read position again.
1. Close the event store, brokers, caches and providers.
1. Stop the event loop and exit with the exit code below.

## Exit Codes

| Code | Meaning                                          |
| ---- | ------------------------------------------------ |
| 0    | Normal shutdown (signal or test mode completion) |
| 1    | Error during processing                          |

## Where to go next

- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md): Retry logic, dead letter queues, and recovery mechanisms
- [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md): Discover, inspect, replay, and purge failed messages
- [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/index.md): Reliably publish domain events via the outbox pattern
- [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md): Process management, Docker, Kubernetes, scaling, and health checks
- [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/index.md): Raise pool limits, enable K8s health probes, run DLQ maintenance, pick subscription profiles, and emit OTEL metrics
- [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/index.md): Pick a profile, cap stream growth, use the circuit breaker, order events per entity, and check consumer lag
- [Logging](https://docs.proteanhq.com/dev/guides/server/logging/index.md): Configure structured logging, enrich wide events with business context, disable auto-configuration
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Observatory dashboard, Prometheus metrics, and subscription lag tracking
- [Multi-Worker Mode](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md): Run multiple Engine processes for higher throughput
- [Engine Architecture](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md): Understand engine internals
- [Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Full configuration reference
- [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): Choose the right subscription
- [Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md): Route background workloads through the backfill lane
- [External Event Dispatch](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md): Deliver published events to external brokers
