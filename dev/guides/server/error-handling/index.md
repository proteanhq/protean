# Error Handling

Message processing fails for all sorts of reasons, and Protean handles those failures the same way across every subscription type. Here is the retry logic, the dead letter queue, and how to recover.

For monitoring failed messages in production, see [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md). For the DLQ CLI commands, see [DLQ Commands](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md).

______________________________________________________________________

## Processing guarantees

Protean provides **at-least-once** delivery for all subscription types. When a handler fails to process a message, the framework retries it a configurable number of times before routing it to a dead letter queue or marking it as exhausted.

Every failure is logged. A stream or event-store subscription also emits a `handler.failed` trace event, and a broker subscription logs `broker.message_failed` only. A message is dropped after its last attempt in two cases: a stream or broker subscription with `enable_dlq = false` discards it, and an event-store subscription with `enable_recovery = false` does not retry it.

______________________________________________________________________

## Subscription error flows

Each subscription type handles failures differently based on its underlying transport, but all share the same configuration model.

### StreamSubscription

Used with Redis Streams for event and command handlers when `default_subscription_type = "stream"`.

**Flow**: Handler fails → NACK + retry → DLQ after exhaustion

1. Handler raises an exception.
1. Retry count incremented. If retries remain, the message is NACKed (returned to the Redis consumer group for re-delivery) after a configurable delay.
1. When retries are exhausted, the message is published to a DLQ stream (`{stream}:dlq`) with enriched metadata, then ACKed from the original stream.
1. If priority lanes are enabled, backfill stream failures route to `{stream}:backfill:dlq`.

A partitioned stream follows a different flow. When the default broker is Redis Streams, a stream category with a `sequential_by` handler is split into partitions, and every stream-subscription handler on that category reads them. After `max_retries` failed attempts the handler halts the partition and leaves the message pending for an operator. Nothing moves to the DLQ, and the other partitions keep running. See [Halt on poison](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering).

**Deserialization errors** skip the retry pipeline in an unpartitioned stream, because retrying a malformed message cannot succeed. A partitioned stream counts them as failed attempts and halts. With the DLQ on, the subscription publishes the message to the DLQ and acks it. With the DLQ off, the subscription logs an error and acks the message, so the message is dropped. When the DLQ publish fails, the subscription waits `retry_delay_seconds` and nacks the message. The message then stays pending and comes back on a later read. No limit caps these attempts, so a message that the DLQ publish rejects every time stays pending until an operator removes it.

```
[server.stream_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

### EventStoreSubscription

Used with event stores (Memory, MessageDB) for event and command handlers when `default_subscription_type = "event_store"` (the default).

**Flow**: Handler fails → position recorded → recovery pass retries

1. Handler raises an exception. The read position advances normally so the subscription is not blocked (avoids the poison-pill problem).
1. The failed position is recorded in-memory and checkpointed to the event store for durability.
1. A periodic recovery pass re-reads the original message from the event store and retries the handler.
1. On success, the position is marked as resolved. After exhausting `max_retries`, it is marked as exhausted and logged.

This approach uses the event store's inherent durability. Events are immutable and always available for replay.

An exhausted event-store position is its own dead-letter queue. The `protean eventstore dlq` commands act on it: `list` shows exhausted positions, `inspect` re-reads the failing event, `replay` runs one through its handler again, and `purge` clears one with a terminal marker. See [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md).

```
[server.event_store_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_recovery = true
recovery_interval_seconds = 30
```

### BrokerSubscription

Used for subscribers that consume messages from external broker streams.

**Flow**: Handler fails → NACK + retry → DLQ after exhaustion

1. Subscriber raises an exception.
1. Retry count incremented. If retries remain, the message is NACKed after a configurable delay.
1. When retries are exhausted, the message is published to a DLQ stream (`{stream}:dlq`), ACKed from the original stream, and logged.

```
[server.broker_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

### OutboxProcessor

Handles **outgoing** messages (domain → broker). Uses exponential backoff with jitter. Failed messages stay in the outbox table with a retry status. No DLQ is needed, because the outbox table itself is durable.

______________________________________________________________________

## Dead letter queue lifecycle

### How messages enter the DLQ

Messages enter the DLQ when:

- A handler or subscriber fails `max_retries` attempts in a row, the first attempt included.
- A message cannot be deserialized (unpartitioned stream subscriptions only).

Each DLQ message preserves the original payload and adds a `_dlq_metadata` dict:

```
{
  "original_stream": "orders",
  "original_id": "msg-abc-123",
  "consumer_group": "OrderHandler",
  "consumer": "OrderHandler-host-12345-a1b2c3",
  "failed_at": "2025-01-15T10:30:00+00:00",
  "retry_count": 3
}
```

### Inspecting and replaying

Use the `protean dlq` CLI commands:

```
# List all DLQ messages
protean dlq list --domain=my_domain

# Filter by subscription
protean dlq list --domain=my_domain --subscription=orders

# Inspect a specific message
protean dlq inspect MSG_ID --domain=my_domain

# Replay a single message back to the original stream
protean dlq replay MSG_ID --domain=my_domain --subscription=orders

# Replay all messages for a subscription
protean dlq replay-all --domain=my_domain --subscription=orders

# Purge all DLQ messages for a subscription
protean dlq purge --domain=my_domain --subscription=orders
```

### Disabling the DLQ

Set `enable_dlq = false` to discard messages after exhausting retries instead of routing them to a DLQ. The message is still ACKed (removed from pending) and logged as a warning.

```
[server.stream_subscription]
enable_dlq = false
```

______________________________________________________________________

## Configuration reference

You set the error-handling options under `[server]` in `domain.toml`:

| Key                                                  | Default | Description                                           |
| ---------------------------------------------------- | ------- | ----------------------------------------------------- |
| `stream_subscription.max_retries`                    | 3       | Attempts in total, the first included, before the DLQ |
| `stream_subscription.retry_delay_seconds`            | 1       | Delay between retries                                 |
| `stream_subscription.enable_dlq`                     | true    | Route to DLQ or discard                               |
| `event_store_subscription.max_retries`               | 3       | Retry attempts before marking exhausted               |
| `event_store_subscription.retry_delay_seconds`       | 1       | Delay between recovery retries                        |
| `event_store_subscription.enable_recovery`           | true    | Enable periodic recovery pass                         |
| `event_store_subscription.recovery_interval_seconds` | 30      | Interval between recovery sweeps                      |
| `broker_subscription.max_retries`                    | 3       | Attempts in total, the first included, before the DLQ |
| `broker_subscription.retry_delay_seconds`            | 1       | Delay between retries                                 |
| `broker_subscription.enable_dlq`                     | true    | Route to DLQ or discard                               |

To override `max_retries`, `retry_delay_seconds` or `enable_dlq` for one handler on a stream subscription, set them under `[server.subscriptions.<HandlerName>]` in `domain.toml`, or in the handler's `subscription_config` option. See [Subscription Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/#configuration-methods). An event-store subscription reads `max_retries`, `retry_delay_seconds` and `enable_recovery` only from `[server.event_store_subscription]`, and never reads `enable_dlq`. A broker subscription reads `max_retries`, `retry_delay_seconds` and `enable_dlq` only from `[server.broker_subscription]`.

______________________________________________________________________

## Version conflict auto-retry

`ExpectedVersionError` is the most common transient failure in event-sourced and version-tracked systems. It occurs when two handlers concurrently modify the same aggregate. The second writer's version check fails because the first writer already advanced the version.

Protean handles this **automatically at the `@handle` wrapper level**. When a handler raises `ExpectedVersionError`, the framework:

1. Catches the exception before it reaches the subscription retry pipeline.
1. Waits with exponential backoff (50 ms → 100 ms → 200 ms …).
1. Re-executes the handler in a **new `UnitOfWork`**, so the aggregate is re-read at the latest version. A handler that runs inside an outer `UnitOfWork` does not retry. Its conflict propagates to the outermost `@handle` handler, which retries the whole chain when version retry is on. A process manager, a `@use_case` or a caller-opened `UnitOfWork` has no retry, so the conflict reaches its caller.
1. After exhausting fast retries (default 3), propagates the error to the subscription for normal retry/DLQ handling.

This is transparent: the subscription does not see transient version conflicts in a handler it runs directly. A command handler that a process manager calls synchronously gets no fast retry, so its conflict reaches the subscription. For a handler the subscription runs directly, only persistent conflicts (extremely rare) surface as failures.

Under `event_processing = "sync"`, event handlers run inside the command's commit, after the command's writes are saved. When version retry is enabled, each event handler and projector still retries its own conflicts. A process manager has no such retry. When the retries run out, the caller of `domain.process()` gets a `TransactionError` whose `__cause__` is the `ExpectedVersionError`. Under `command_processing = "sync"` the command is not run again, since its writes are already saved. Under `command_processing = "async"` the failed command is redelivered by its subscription and runs again. A conflict on the command's own writes still raises `ExpectedVersionError`, and the command handler retries it when version retry is enabled.

### Why this works

Each retry creates a new `UnitOfWork`. The handler re-reads the aggregate from the event store (or database), which now reflects the concurrent write. The handler's business logic executes against the current state, and the write succeeds.

### Configuration

Version retry is **enabled by default** with sensible defaults. Configure it under `[server.version_retry]` in `domain.toml`:

```
[server.version_retry]
enabled = true            # Set false to disable auto-retry
max_retries = 3           # Fast retries before propagating to subscription
base_delay_seconds = 0.05 # 50ms initial backoff delay
max_delay_seconds = 1.0   # Cap backoff at 1 second
```

| Key                  | Default | Description                                |
| -------------------- | ------- | ------------------------------------------ |
| `enabled`            | `true`  | Enable/disable version conflict auto-retry |
| `max_retries`        | `3`     | Number of fast retries before propagating  |
| `base_delay_seconds` | `0.05`  | Initial backoff delay (doubles each retry) |
| `max_delay_seconds`  | `1.0`   | Maximum backoff delay cap                  |

With the defaults, worst-case retry adds 350 ms (50 + 100 + 200 ms) before the handler either succeeds or the error escalates to the subscription.

### Disabling auto-retry

```
[server.version_retry]
enabled = false
```

When disabled, `ExpectedVersionError` propagates immediately to the subscription retry/DLQ pipeline, like any other exception.

### When auto-retry is not enough

Auto-retry works well for idempotent operations where either outcome is acceptable (e.g., updating user preferences). But not all version conflicts are equal. Some mean a real business problem (e.g., two customers booking the same seat), and others require merge logic.

A handler cannot tell these apart by catching `ExpectedVersionError` itself. Depending on the adapter and the aggregate, the conflict surfaces inside `repo.add` or when the handler's unit of work commits, after the handler method returns. A `try`/`except` inside the method either never sees the conflict or catches it and stops the retry. Put the decision in the aggregate instead. Each retry reloads the aggregate, and its preconditions run again: a seat that is now taken raises a domain exception, and a cart that has changed is merged or rejected.

For a full treatment of the three conflict categories (last writer wins, business rejection, conditional merge), see [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md).

______________________________________________________________________

## Custom error handling

Every handler and subscriber class can override `handle_error()` to implement custom error logic:

```
import logging

logger = logging.getLogger(__name__)


class ExternalServiceUnavailable(Exception):
    """The warehouse API did not answer."""


class Order(Aggregate):
    sku: String(max_length=20, required=True)
    quantity: Integer(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    sku: String(max_length=20, required=True)
    quantity: Integer(required=True)


def reserve_stock(event):
    """Call the warehouse API."""
    if not warehouse.online:
        raise ExternalServiceUnavailable("warehouse API timed out")
    if event.quantity <= 0:
        raise ValueError(f"cannot reserve {event.quantity} of {event.sku}")
    warehouse.reserved.append(event.sku)


def alert_ops_team(failure, message):
    """Page the operations team."""
    alerts.append((failure, message))


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        reserve_stock(event)

    @classmethod
    def handle_error(cls, exc, message):
        """Called when the handler raises an exception."""
        for failure in _each(exc):
            if isinstance(failure, ExternalServiceUnavailable):
                alert_ops_team(failure, message)
        # `{exc}` on a group prints a count and drops every cause.
        logger.error(
            "OrderEventHandler failed: %s",
            "; ".join(f"{type(f).__name__}: {f}" for f in _each(exc)),
        )


def _each(exc):
    """Yield each failure, flattening an exception group."""
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            yield from _each(inner)
    else:
        yield exc
```

The `handle_error()` callback receives the exception and the original message. If `handle_error()` itself raises, the exception is caught and logged, the engine continues processing.

When a handler class has several `@handle` methods for one event and more than one of them fails, `exc` is an `ExceptionGroup` holding every failure. Code that matches on exception type therefore has to look at the members of the group. When a handler method raises its own group, that group arrives in `exc` the same way. For that reason, the `_each` helper in the example above unwraps every group and does not read it as a count of failed methods. [Classify async processing errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/index.md) works this through in full.

______________________________________________________________________

## Trace events

The server emits trace events for observability:

| Event            | When                           | Key metadata                           |
| ---------------- | ------------------------------ | -------------------------------------- |
| `message.acked`  | Message processed successfully | `stream`, `handler`                    |
| `message.nacked` | Message failed, will retry     | `stream`, `retry_count`, `max_retries` |
| `message.dlq`    | Message moved to DLQ           | `stream`, `dlq_stream`, `retry_count`  |
| `handler.failed` | Handler raised an exception    | `handler`, `error`                     |

These events are visible in the [Observatory](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md) dashboard and can be used for alerting.

______________________________________________________________________

## Operational runbooks

### Inspect a failure

```
# Find the failed message
protean dlq list --domain=my_domain

# Get full details
protean dlq inspect MSG_ID --domain=my_domain
```

Review the payload, error metadata, and retry count to determine the root cause.

### Replay after fixing the bug

1. Fix the handler code that caused the failure.
1. Deploy the fix.
1. Replay the message:

```
protean dlq replay MSG_ID --domain=my_domain --subscription=orders
```

### Bulk replay

After a transient issue (network outage, dependency downtime) is resolved:

```
protean dlq replay-all --domain=my_domain --subscription=orders
```

### Clear stale DLQ messages

If messages are no longer relevant (e.g., superseded by newer events):

```
protean dlq purge --domain=my_domain --subscription=orders
```

______________________________________________________________________

## Next steps

- [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md): Classify version conflicts by business meaning
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Observatory dashboard and metrics
- [Logging](https://docs.proteanhq.com/dev/guides/server/logging/index.md): Structured logging configuration
- [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md): Process management and scaling
- [Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md): Route background workloads
