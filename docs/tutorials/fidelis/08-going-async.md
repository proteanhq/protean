# Chapter 8: Going Async with the Server

Processing everything synchronously was fine for development. But in
production, a slow compliance check should not block the deposit
response. Now we configure Redis as the message broker, Message DB as the
event store, and SQLite as the database, and start the Protean server for
asynchronous processing.

## The Outbox Pattern

When an aggregate raises events, they need to reach event handlers and
projectors reliably. Protean uses the **outbox pattern**:

1. When the Unit of Work commits, Protean appends the events to the
   **event store**, then commits a row for each event to the **outbox
   table** in the database. If the process stops between the two writes,
   the server adds the missing outbox rows for recent events from the
   event store when it starts. [The event store is the durable anchor](../../concepts/async-processing/outbox.md#the-event-store-is-the-durable-anchor)
   describes the order of the two writes.
2. The **outbox processor** reads from the outbox table and publishes
   events to Redis Streams.
3. **StreamSubscriptions** consume from Redis Streams and dispatch to
   handlers.

This guarantees **at-least-once delivery**. Events are never lost, even if
Redis is temporarily unavailable.

## Installing the Adapters

Redis, Message DB and SQLite each come with an extra:

```shell
pip install "protean[shell,redis,message-db,sqlite]"
```

## Configuration

Create a `domain.toml` file in your project directory, next to
`fidelis.py`:

```toml
--8<-- "guides/getting-started/es-tutorial/ch08/project/domain.toml"
```

Key settings:

- **`event_processing = "async"`** and **`command_processing = "async"`**:
  Events and commands go to the server instead of being processed inline.
  They are top-level keys, so they come before the first `[table]` header.
- **`databases.default`**: A SQLite file, `fidelis.db`, holds the outbox
  table and the `AccountSummary` projection. Your script and the server
  run as separate processes and both read this file.
- **`brokers.default`**: Redis is the message broker. The Redis broker
  reads its address from `URI`.
- **`event_store`**: Message DB stores the events and commands, so every
  process sees the same streams.
- **`default_subscription_type = "stream"`**: Use `StreamSubscription`
  (Redis Streams with consumer groups) for each handler that does not set
  its own type.
- **`outbox.enabled = true`**: Protean writes each event to an outbox table,
  and the server publishes the rows to Redis.
- **`enable_dlq = true`**: Failed messages go to a dead-letter queue
  instead of being lost.

## Starting Docker Services

Start Redis and Message DB:

```shell
docker run -d --name fidelis-redis -p 6379:6379 redis:7-alpine
docker run -d --name fidelis-message-db -p 5433:5432 ethangarofolo/message-db:1.3.1
```

Message DB listens on port 5433, the port in `database_uri`. Set
`REDIS_URL` or `MESSAGE_DB_URL` to use other addresses.

Then create the outbox and projection tables in `fidelis.db`:

```shell
$ protean db setup --domain fidelis
Database tables created successfully.
```

## Reading Commands from the Event Store

Protean stores every async command in the event store. The command handler in
this chapter reads its commands from there:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch08/domain.py:command_handler_subscription"
```

`subscription_type="event_store"` overrides `default_subscription_type`
for this handler. The other handlers and the projector keep the
`StreamSubscription` default. A command handler that keeps the default gets
its commands through the outbox and Redis Streams, as events do.

## Starting the Server

The Protean server is a long-running process that reads commands from the
event store and events from Redis Streams, and dispatches them to
handlers. Start it in one terminal:

```shell
protean server --domain fidelis
```

The `WARNING` log level in `fidelis.py` keeps the server quiet. Set
`PROTEAN_LOG_LEVEL=INFO` to see the engine log one line for each
subscription it starts, then `engine.started`:

```shell
$ PROTEAN_LOG_LEVEL=INFO protean server --domain fidelis
2026-12-22T03:39:15.088833Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=fidelis.ComplianceAlertHandler
2026-12-22T03:39:15.089137Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=fidelis.NotificationHandler
2026-12-22T03:39:15.089198Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=commands:fidelis::account:command
2026-12-22T03:39:15.089580Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=fidelis.AccountSummaryProjector-fidelis::account
2026-12-22T03:39:15.089626Z [info     ] engine.outbox_processor_started [protean.server.engine] causation_id= correlation_id= processor=outbox-processor-default-to-default
2026-12-22T03:39:15.089669Z [info     ] engine.started                 [protean.server.engine] broker_subscription_count=0 causation_id= correlation_id= outbox_enabled=True subscription_count=4
...
```

Each handler on a `StreamSubscription` gets its own **consumer group** in
Redis. This means:

- Each handler maintains its own read position
- Multiple instances of the same handler can run in parallel (horizontal
  scaling)
- A slow handler does not block other handlers
- Failed messages are retried automatically before moving to the DLQ

## Sending Commands Asynchronously

With async processing enabled, `domain.process()` does not run the handler.
It stores the command in the event store, in the aggregate's command stream,
and returns the command's position in that stream:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch08/domain.py:usage"
```

With the server running, run the script in a second terminal:

```shell
$ python fidelis.py
OpenAccount stored at position 0
```

The server reads the stored command and dispatches it to
`AccountCommandHandler`. The handler raises `AccountOpened`, the outbox
processor publishes it to Redis, and `NotificationHandler` prints in the
server's terminal:

```shell
  [NOTIFICATION] Welcome, Alice Johnson! Your account ACC-001 is now active.
```

## How StreamSubscription Works

```
                 Unit of Work commit
                  │               │
         ┌────────▼────┐   ┌──────▼──────┐
         │ Event Store │   │   Outbox    │
         │ (Message DB)│   │ (fidelis.db)│
         └─────────────┘   └──────┬──────┘
                                  │ (outbox processor publishes)
                           ┌──────▼──────┐
                           │Redis Stream │
                           │(fidelis::   │
                           │  account)   │
                           └──┬───┬───┬──┘
                              │   │   │ (consumer groups)
                  ┌───────────┘   │   └───────────┐
           ┌──────▼──────┐ ┌──────▼──────┐ ┌──────▼──────┐
           │  Projector  │ │ Compliance  │ │Notification │
           │  Consumer   │ │  Consumer   │ │  Consumer   │
           │   Group     │ │   Group     │ │   Group     │
           └─────────────┘ └─────────────┘ └─────────────┘
```

Each consumer group reads independently. If the compliance handler is
slow, the projector and notification handler continue at full speed.

## StreamSubscription vs. EventStoreSubscription

| | StreamSubscription | EventStoreSubscription |
|---|-------------------|----------------------|
| **Backed by** | Redis Streams | Event store directly |
| **Delivery** | At-least-once via consumer groups | At-least-once via position tracking |
| **DLQ** | Built-in | Failed-position stream, managed with `protean eventstore dlq` |
| **Retries** | Configurable with backoff | In a periodic recovery pass (`max_retries`, `retry_delay_seconds`) |
| **Use for** | Production handlers | Projections, replay, debugging |

[Subscription Types](../../reference/server/subscription-types.md)
compares the two in full.

## What We Built

- **Redis** as the message broker, **Message DB** as the event store and
  **SQLite** as the database, configured in `domain.toml`.
- The **outbox pattern** for reliable event delivery.
- **StreamSubscription** with consumer groups, retries, and DLQ.
- An `EventStoreSubscription` for the command handler.
- The **Protean server** (`protean server`) for async processing.
- An understanding of how events flow from the aggregate through the
  outbox to Redis Streams to handlers.

In the next chapter, we will add account-to-account transfers, a
multi-aggregate workflow that needs a process manager.

## Full Source

??? example "fidelis.py after chapter 8"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch08/domain.py:full"
    ```

??? example "domain.toml after chapter 8"

    ```toml
    --8<-- "guides/getting-started/es-tutorial/ch08/project/domain.toml"
    ```

## Next

[Chapter 9: Transferring Funds →](09-transferring-funds.md)
