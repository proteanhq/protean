# Subscription Types

Protean provides two subscription types for connecting handlers to message
sources. Each is optimized for different use cases and provides different
guarantees.

## Overview

| Feature | StreamSubscription | EventStoreSubscription |
| ------- | ------------------ | ---------------------- |
| **Message Source** | Redis Streams | Event Store |
| **Delivery Pattern** | Push (blocking read) | Poll |
| **Consumer Groups** | Yes | No |
| **Horizontal Scaling** | Yes | Limited |
| **Dead Letter Queue** | Yes | Failed-position stream |
| **Automatic Retries** | Yes | Yes, in a periodic recovery pass |
| **Position Tracking** | Redis (automatic) | Event Store (manual) |
| **Recommended For** | Production workloads | Projections, replay, debugging |

## StreamSubscription

`StreamSubscription` uses Redis Streams with consumer groups for reliable,
scalable message processing. This is the **recommended subscription type for
production workloads**.

!!! note
    Under asynchronous processing, a handler with a stream subscription needs
    `enabled = true` under
    [`[outbox]`](../configuration/index.md#outbox). The
    [transactional outbox](../../concepts/async-processing/outbox.md) publishes the
    events committed to your database to Redis Streams. In a domain with
    synchronous processing, `enabled = false` is also valid, and the handler then
    runs in the process that raises the event.

### How It Works {#stream-how-it-works}

```mermaid
sequenceDiagram
    participant App as Application
    participant DB as Database
    participant OB as Outbox
    participant OP as Outbox Processor
    participant RS as Redis Stream
    participant SS as StreamSubscription
    participant H as Handler

    App->>DB: Save aggregate + events
    App->>OB: Write to outbox (same transaction)
    OP->>OB: Poll outbox
    OP->>RS: Publish to stream
    SS->>RS: XREADGROUP (blocking)
    RS-->>SS: Messages
    SS->>H: Process message
    H-->>SS: Success
    SS->>RS: XACK (acknowledge)
```

### Key Features {#stream-key-features}

#### Consumer Groups

Multiple instances of your application can process messages in parallel:

```text
Stream: orders
├── Consumer Group: OrderEventHandler
│   ├── Consumer: order-handler-host1-12345-abc123
│   ├── Consumer: order-handler-host2-12346-def456
│   └── Consumer: order-handler-host3-12347-ghi789
```

Each message goes to one consumer in the group at a time, so the group scales
horizontally. A crash before the acknowledgement redelivers the message.

#### Blocking Reads

StreamSubscription uses Redis's `XREADGROUP` with blocking, which means:

- No CPU-intensive polling
- Low latency - messages are delivered as soon as available
- Configurable timeout for periodic maintenance (the Redis broker caps each
  wait at 1000 ms)

```python
# fragment
# Internally uses blocking read
messages = broker.read_blocking(
    stream=stream_category,
    consumer_group=consumer_group,
    consumer_name=consumer_name,
    timeout_ms=5000,  # Redis caps the wait at 1 second
    limit=100,        # Read up to 100 messages
)
```

#### Dead Letter Queue

Failed messages are moved to a DLQ after exhausting retries:

```text
Stream: orders
├── Main stream: orders (normal messages)
└── DLQ stream: orders:dlq (failed messages)
```

A DLQ message is the original message with a `_dlq_metadata` key added for
debugging. It holds these fields:

| Field | Meaning |
|-------|---------|
| `original_stream` | Stream the message failed on |
| `original_id` | Broker ID of the message on that stream |
| `consumer_group` | Fully qualified name of the handler. For a command, the name of the dispatcher that serves the aggregate's command handlers |
| `consumer` | Consumer that made the last attempt: handler name, host, process ID and a random suffix |
| `failed_at` | Time of the last failure |
| `retry_count` | Attempts made. A message that cannot be deserialized records `max_retries` |

With priority lanes on, Protean counts retries per stream and entry ID. A primary entry and
a backfill entry with the same ID have separate counts.

##### Managing DLQ Messages

Protean provides built-in tools to inspect and act on DLQ messages without
writing custom scripts:

- **CLI**: Use [`protean dlq`](../cli/data/dlq.md) to list, inspect, replay, or
  purge DLQ messages from the terminal.
- **Observatory**: The [DLQ tab](observability.md) in the Observatory dashboard
  provides a web UI and REST API (`/api/dlq/*`) for the same operations.

See [Dead Letter Queues](../../guides/server/dead-letter-queues.md) for the
steps.

#### Automatic Retries

Failed messages are automatically retried with configurable delays:

```python
--8<-- "reference/server/subscription-types/001/domain.py:model"
--8<-- "reference/server/subscription-types/001/domain.py:retries"
```

A stream subscription reads what the [outbox](../configuration/index.md#outbox)
publishes:

```python
--8<-- "reference/server/subscription-types/001/domain.py:outbox"
```

### StreamSubscription Configuration Options

See [StreamSubscription
Options](./configuration.md#streamsubscription-options) for each option and its
default.

#### Asynchronous commands {#stream-asynchronous-commands}

The first command handler registered for a stream category decides the
[subscription type](./configuration.md#streamsubscription-options) of that category.
When the outbox is on and that type is `stream`, `domain.process()` writes an
asynchronous command to the event store and to the outbox, and the server runs its
handler from the broker. When the outbox is off and that type is `stream`,
`domain.process()` [raises `ConfigurationError`](./configuration.md#asynchronous-command-with-the-outbox-off)
and stores nothing. When no Unit of Work is active and the outbox row
cannot be saved, `domain.process()` raises `TransactionError`. The command is
then stored and never handled. A command whose `sequential_by` value cannot name
a partition [raises `ValidationError`](sequential-by.md) and is not stored.

#### Stream retention {#stream-retention}

After each batch, a StreamSubscription trims the stream it just read from. The
broker removes only the entries that every consumer group on the stream has
read and acknowledged. No setting controls the trim.

Each consumer group sets a bound. A group with pending entries (delivered but
not yet acknowledged) keeps its oldest pending entry and everything after it.
A group with no pending entries keeps the last entry it read and everything
after it.
The broker trims below the lowest bound across all groups, so no group that
exists at trim time loses an entry it still needs, and a pending entry is still
there when a retry or a claim reads it. A handler added later starts at the
oldest entry left in the stream, and does not see the entries already trimmed.
The trim removes nothing from the event store.

A consumer group that never reads keeps the whole stream. Its last-delivered
position stays at `0-0`, so it always holds the lowest bound, and the stream
grows until you delete that group. This happens with a consumer that died
before its first read. A handler you removed without deleting its group stops
trimming in the same way, from the last entry that group read.

A stream with no consumer group is not trimmed. Trimming is approximate
(Redis's `~`): the broker removes whole nodes of entries, so the stream can
stay a little above the bound. There is no time-based TTL.

Only a broker that declares `STREAM_RETENTION`, such as Redis Streams, trims.
On any other broker the subscription does not call the trim.

When some handler declares [`sequential_by`](sequential-by.md) on a category
and the broker partitions streams, every handler on that category runs on a
partitioned subscription that reads per-key partition streams, whether or not
it declares `sequential_by` itself. That subscription does not trim them.

### When to Use {#stream-when-to-use}

Use StreamSubscription when you need:

- **Production reliability**: At-least-once delivery with DLQ
- **Horizontal scaling**: Multiple consumers processing in parallel
- **Retry handling**: Automatic retries for transient failures
- **Low latency**: Blocking reads minimize delay

## EventStoreSubscription

`EventStoreSubscription` reads messages directly from the event store. It's
designed for scenarios where you need direct access to the event stream.

### How It Works {#eventstore-how-it-works}

```mermaid
sequenceDiagram
    participant ES as Event Store
    participant ESS as EventStoreSubscription
    participant H as Handler
    participant PS as Position Store

    ESS->>PS: Load last position
    PS-->>ESS: Position: 42
    loop Polling Loop
        ESS->>ES: Read from position 43
        ES-->>ESS: Messages [43, 44, 45]
        ESS->>H: Process message 43
        H-->>ESS: Success
        ESS->>H: Process message 44
        H-->>ESS: Success
        ESS->>PS: Update position to 45
    end
```

### Key Features {#eventstore-key-features}

#### Direct Event Store Access

Reads events directly from the event store, preserving the complete event
history:

```python
# fragment
messages = event_store.read(
    stream_category,
    position=current_position + 1,
    limit=messages_per_tick,
)
```

#### Position Tracking

Position is stored in the event store itself as a special message type:

```python
# fragment
# Position stream name
# subscriber_name is the handler's fully qualified class name
f"position-{subscriber_name}-{stream_category}"

# Stored as Read position message
{
    "data": {"position": 145},
    "metadata": {
        "headers": {"type": "Read"},
        "domain": {"kind": "READ_POSITION", "origin_stream": "orders"},
    },
}
```

#### Renamed handlers {#renamed-handler}

The position stream and the Redis consumer group take their names from the fully
qualified name of the event handler, projector, process manager or subscriber. The
name includes the module. A handler that you rename, or move to another class or module,
starts again from the first message in the stream and repeats its side effects. To keep
the position after a rename or a move within the module, set `__qualname__` in the class
body to the old name:

```python
# fragment
class Outer:
    class OrderEventHandler(EventHandler, part_of=Order):
        __qualname__ = "OrderEventHandler"
```

#### Origin Stream Filtering

Filter messages by their origin stream. Use this filter when your handler
processes events raised in response to specific commands:

```python
--8<-- "reference/server/subscription-types/001/domain.py:origin_filter"
```

### EventStoreSubscription Configuration Options

See [EventStoreSubscription
Options](./configuration.md#eventstoresubscription-options) for each option and
its default.

#### Idle backoff {#eventstore-idle-backoff}

An idle EventStoreSubscription waits longer between reads, so it does not query
the event store in a tight loop. With `tick_interval` 0, it waits 10 ms after
the first empty read. With a longer `tick_interval`, the wait doubles from
`tick_interval`. Each further empty read doubles it again, up to
`max_tick_interval`. A read that returns messages sets the wait back
to `tick_interval`. On a category subscription, a read whose messages are all
dropped by the `origin_stream` filter counts as empty. On a `$all`
subscription, a read held at a gap counts as empty, and a read that moves the
cursor counts as a read that returns messages. The cursor moves past snapshot
rows, an abandoned gap, and messages the `origin_stream` filter drops. The
backoff adds at most
`max_tick_interval` seconds, or `tick_interval` seconds when that is longer,
before the subscription reads a new message.

### When to Use {#eventstore-when-to-use}

Use EventStoreSubscription when you need:

- **Projections**: Building read models from event history
- **Event replay**: Reprocessing historical events
- **Debugging**: Inspecting event flow in development
- **Single-worker scenarios**: When horizontal scaling isn't needed

### Production Warning

When using EventStoreSubscription in production, Protean logs a warning:

```text
⚠️ EventStoreSubscription is being used in production.
For production workloads, consider using StreamSubscription which provides:
transactional outbox pattern, automatic retry mechanisms,
dead letter queue, and horizontal scaling with consumer groups.
```

This warning appears when `PROTEAN_ENV`, `PYTHON_ENV`, `ENV`, or `ENVIRONMENT`
is set to `production`, `prod`, or `prd`.

## Recommendation Summary

| Scenario | Recommended Type |
| -------- | ---------------- |
| Production event handlers | StreamSubscription |
| Production command handlers | StreamSubscription |
| Projections/read models | EventStoreSubscription |
| Event replay | EventStoreSubscription |
| Development/debugging | Either (EventStoreSubscription simpler) |
| High-throughput processing | StreamSubscription |
| Single-server deployment | Either |

## Configuration Examples

!!!note
    If you do not explicitly specify a `subscription_type` or `subscription_profile`, Protean uses the defaults from your domain configuration.

### StreamSubscription Configuration

```python
--8<-- "reference/server/subscription-types/001/domain.py:stream_config"
```

Or using a profile:

```python
--8<-- "reference/server/subscription-types/001/domain.py:stream_profile"
```

### EventStoreSubscription Configuration

```python
--8<-- "reference/server/subscription-types/001/domain.py:event_store_config"
```

Or using a profile:

```python
--8<-- "reference/server/subscription-types/001/domain.py:projection_profile"
```

## Monitoring lag

Both subscription types support lag monitoring through the CLI, Observatory
API, and Prometheus metrics. Lag is computed differently for each type:

| Type | How lag is calculated |
|------|----------------------|
| **EventStoreSubscription** | `category_head_position(category) - current_position` where `current_position` is read from the handler's `position-{subscriber}-{category}` stream |
| **StreamSubscription** | Redis `XINFO GROUPS` native `lag` field (Redis 7.0+). When Redis has no lag to report (before 7.0, or when it sends nil), the messages after `last-delivered-id` are counted with `XRANGE` |

Check subscription lag from the CLI:

```bash
protean subscriptions status --domain=my_app
```

Or query the Observatory:

```bash
curl http://localhost:9000/api/subscriptions
```

See [`protean subscriptions`](../cli/runtime/subscriptions.md) for full CLI
documentation and [Observability](observability.md) for the Observatory API.

## Related pages

- [Configuration](configuration.md): Learn about configuration profiles and
  the priority hierarchy
- [Outbox Pattern](../../concepts/async-processing/outbox.md): Understand how StreamSubscription uses the
  transactional outbox
