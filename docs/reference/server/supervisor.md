# Multi-Worker Mode

Protean can run multiple Engine worker processes from a single CLI invocation
using the `--workers` flag. The **Supervisor** spawns N independent processes,
each running its own Engine with a dedicated event loop and domain
initialization. Workers coordinate implicitly through Redis consumer groups and
database-level locking. They need no IPC or shared memory.

## When to Use Multiple Workers

| Scenario | Recommendation |
|----------|----------------|
| Low-volume domains, development | Single worker (`--workers 1`, the default) |
| High message throughput | Multiple workers to parallelize processing |
| CPU-bound handlers | Multiple workers to utilize multiple cores |
| High availability | Multiple workers so surviving workers continue if one crashes |

Multiple workers are most effective with **StreamSubscription**, where Redis
consumer groups distribute messages across consumers automatically. Each message
goes to one worker in the group at a time. A crash before the acknowledgement
redelivers it, so a handler can see a message twice.

!!! important "Prerequisite: Stream subscriptions"
    Multi-worker mode requires every event handler, command handler, projector
    and process manager to resolve to a stream subscription, through
    `default_subscription_type = "stream"` in your domain configuration or a
    per-handler setting. Stream subscriptions read what the
    [transactional outbox](../../concepts/async-processing/outbox.md) publishes,
    through Redis consumer groups that distribute messages across workers.

    ```toml
    --8<-- "reference/server/supervisor/stream_subscriptions.toml"
    ```

    See [Subscription Types](subscription-types.md) for details on the two
    subscription types and [Configuration Reference](../configuration/index.md#server)
    for the full list of server options.

!!! note
    **EventStoreSubscription** does not distribute messages across workers.
    With `--workers` above 1, the Supervisor refuses to start when any handler
    resolves to an event-store subscription, and names those handlers. The
    `--allow-event-store-multiworker` flag overrides the refusal, and every
    worker then processes the same events. See
    [`protean server`](../cli/runtime/server.md#multiple-workers-and-the-event-store-single-writer-boundary).

## Starting Multiple Workers

```bash
# Start 4 worker processes
protean server --domain=my_domain --workers 4

# With debug logging
protean --log-level DEBUG server --domain=my_domain --workers 4

# With test mode (each worker processes available messages and exits)
protean server --domain=my_domain --workers 4 --test-mode
```

## How It Works

The multi-worker architecture follows the **prefork model**:

```mermaid
graph TD
    subgraph Supervisor["Supervisor (signal handling, monitoring, shutdown)"]
        W0["Worker 0<br/>Engine + Domain"]
        W1["Worker 1<br/>Engine + Domain"]
        W2["Worker 2<br/>Engine + Domain"]
    end

    W0 --> Redis
    W1 --> Redis
    W2 --> Redis

    Redis["Redis (shared broker)<br/>Consumer groups distribute messages"]
```

1. The **Supervisor** spawns N worker processes using Python's `multiprocessing`
   module with the `spawn` start method (safe on all platforms, avoids
   fork-related issues with asyncio event loops and database connections).

2. Each **worker** independently derives the domain from the domain path,
   initializes it, creates its own Engine, and runs the event loop.

3. Workers coordinate through infrastructure:
   - **Redis consumer groups** distribute stream messages so each message goes
     to one worker at a time. A crash before the acknowledgement redelivers it.
   - **Database-level locking** in the OutboxProcessor prevents duplicate
     publishing when multiple workers poll the outbox table.

4. The Supervisor monitors workers and handles shutdown signals.

## Worker Coordination

### Stream Messages

Redis consumer groups distribute messages across workers automatically. When
multiple workers subscribe to the same stream, Redis assigns each message to
one consumer. No application-level coordination is needed.

### Outbox Processing

Each worker runs its own OutboxProcessor. To prevent multiple workers from
publishing the same outbox message, the processor uses database-level row
locking. A worker claims a message by transitioning it from `PENDING` to
`PROCESSING` with an atomic operation. If another worker tries to claim the
same message, the operation fails and that worker moves on.

See [Outbox Pattern](../../concepts/async-processing/outbox.md#multi-worker-support) for details on the locking
mechanism.

## Signal Handling

The Supervisor installs handlers for `SIGINT`, `SIGTERM`, and `SIGHUP` (where
available). When a signal is received:

1. The Supervisor sends `SIGTERM` to each living worker process.
2. Each worker runs the engine's [shutdown
   sequence](hardening.md#shutdown-sequence).
3. The Supervisor waits for workers to exit. The wait is the workers'
   [`server.drain_timeout`](hardening.md#serverdrain_timeout) plus 5
   seconds, and never less than 30 seconds.
4. Workers that do not stop within the timeout are forcefully killed with
   `SIGKILL`.

Messages that a stopped worker had read and not handled wait for a later start.
See [`server.reclaim_idle_seconds`](hardening.md#serverreclaim_idle_seconds).
A partitioned subscription ([`sequential_by`](sequential-by.md)) does not wait
for a later start: the partition's next lease owner claims its pending messages.

The Supervisor ignores a second signal that arrives while shutdown is already
in progress.

`SIGTERM` to the Supervisor is the only way to quiesce every worker at once.
`POST /drainz` drains the single worker whose health server answered it, since
workers share no IPC. See
[`/drainz` drains one worker](hardening.md#drainz-drains-one-worker).

## Monitoring Workers

The Supervisor continuously monitors worker processes:

- **Clean exit** (exit code 0): The worker is removed from the pool and logged.
- **Crash** (non-zero exit code): The worker is removed, the event is logged as
  an error, and the Supervisor's exit code is set to 1.
- **All workers exited**: The Supervisor exits with the appropriate code.

!!! note
    The Supervisor does not automatically restart crashed workers. If you need
    automatic restarts, use a process manager (systemd, Docker, Kubernetes) to
    restart the entire `protean server` command.

## Exit Codes

See [Exit codes](../cli/runtime/server.md#exit-codes) of `protean server`. The
command exits with the Supervisor's `exit_code`.

## Programmatic Usage

You can use the Supervisor directly in Python code:

```python
--8<-- "reference/server/supervisor/001/domain.py:construct"
```

`run()` spawns the workers and blocks until they all exit:

```python
# fragment
supervisor.run()

print(f"Exit code: {supervisor.exit_code}")
```

`log_level`, `log_format` and `log_config` set up logging in each worker the way
the CLI's `--log-level`, `--log-format` and `--log-config` flags do. `log_config`
takes a `dictConfig` dict. `log_level` must be one of `DEBUG`, `INFO`,
`WARNING`, `ERROR` or `CRITICAL`, and `log_format` one of `auto`, `console` or
`json`. Any other value raises `ValueError`.

The `log_level`, `log_format`, and `log_config` arguments do not set up logging
in your own process. With more than one worker, every worker sends its records
to the supervisor, and the supervisor writes them with the handlers on its root
logger. Their levels and formatters decide what you see. With no handlers
there, the supervisor writes to stdout at
INFO, so worker DEBUG records are dropped. Set up logging before you call
`run()`:

```python
--8<-- "reference/server/supervisor/002/domain.py:debug_logging"
```

Then call `supervisor.run()`.

The `debug` argument is deprecated and is removed in 0.20.0. Pass
`log_level="DEBUG"` instead. When a call passes both, `log_level` applies. `Reloader` takes the same arguments and has the
same deprecation.

## Production Deployment

See [Production Deployment](../../guides/server/production-deployment.md) for the
systemd, Docker and Kubernetes manifests, and its [variant for several
workers](../../guides/server/production-deployment.md#several-workers-in-one-pod).

## Related pages

- [Running the Server](../../guides/server/index.md): CLI options, single-worker mode, and
  general deployment guidance
- [Outbox Pattern](../../concepts/async-processing/outbox.md): How the outbox ensures reliable delivery in
  multi-worker deployments
- [Engine Architecture](../../concepts/async-processing/engine.md): How each worker's Engine processes
  messages
