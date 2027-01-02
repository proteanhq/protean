# Chapter 12: Going Async with the Server

Processing everything synchronously was fine for development. But a customer placing an order should not wait while the system updates the catalog projection, stocks inventory, and sends notifications. Now we configure Redis as the message broker, Message DB as the event store and the outbox pattern for reliable delivery. Then we start the Protean server, which runs the event handlers and projectors in their own process.

## The Outbox Pattern

When an aggregate raises events, they need to reach event handlers and projectors reliably. Protean uses the **outbox pattern**:

1. When the Unit of Work commits, it writes each event to the **outbox table** in the same database transaction as the aggregate.
1. The **outbox processor** in the server reads from the outbox table and publishes the events to Redis Streams.
1. **StreamSubscriptions** consume from Redis Streams and dispatch to handlers.

This guarantees **at-least-once delivery**. Events are never lost, even if Redis is temporarily unavailable.

## Installing the Adapters

This chapter uses PostgreSQL for storage, Redis as the message broker and Message DB as the event store. Install the extras:

```
pip install "protean[shell,postgresql,redis,server,message-db]"
```

## Configuration

Replace `domain.toml` in the project root with this file:

```
event_processing = "async"
command_processing = "sync"

[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://postgres:postgres@localhost:5432/bookshelf}"

[brokers.default]
provider = "redis"
URI = "${REDIS_URL|redis://localhost:6379/0}"

[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://message_store@localhost:5433/message_store}"

[outbox]
enabled = true

[server]
default_subscription_type = "stream"
messages_per_tick = 100

[server.stream_subscription]
blocking_timeout_ms = 100
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true

[test]
event_processing = "sync"
command_processing = "sync"

[test.databases.default]
provider = "memory"

[test.event_store]
provider = "memory"

[test.brokers.default]
provider = "inline"
```

`event_processing` and `command_processing` sit above the first table header. TOML puts every key after a header into that table, so the domain reads these two only at the top of the file.

Key settings:

- **`event_processing = "async"`**: Events flow through the broker instead of being processed inline.
- **`command_processing = "sync"`**: The process that calls `domain.process()` runs the command handler. See [Queuing a Command](#queuing-a-command).
- **`brokers.default.provider = "redis"`**: Use Redis as the message broker. The Redis broker reads its connection string from `URI`.
- **`event_store.provider = "message_db"`**: The server and the CLI run in their own processes, and they read the same events from Message DB. An in-memory event store holds events in one process only.
- **`default_subscription_type = "stream"`**: Use `StreamSubscription` (Redis Streams with consumer groups) for all handlers.
- **`outbox.enabled = true`**: Protean writes each event to an outbox table in the same transaction as the aggregate. The server publishes the rows to Redis.
- **`max_retries = 3`**: The server runs a failing handler three times in all, `retry_delay_seconds` apart, before it gives up on the message.
- **`enable_dlq = true`**: Failed messages go to a dead-letter queue instead of being lost.
- **`[test]`**: Protean's pytest plugin sets `PROTEAN_ENV=test` unless the variable is already set, so the domain applies this section when the tests run. The tests then process everything synchronously with in-memory adapters and need no running services.

## Starting Docker Services

You need Redis and Message DB running alongside PostgreSQL:

```
docker run -d --name bookshelf-redis -p 6379:6379 redis:7-alpine
docker run -d --name bookshelf-message-db -p 127.0.0.1:5433:5432 \
  -e POSTGRES_HOST_AUTH_METHOD=trust ethangarofolo/message-db:1.3.1
```

The outbox needs a table in the database. Run the setup command again to create it:

```
protean db setup --domain bookshelf
```

## Starting the Server

The Protean server is a long-running process that polls Redis Streams and dispatches messages to handlers. At start it logs one line for each subscription, one for the outbox processor and one when the engine is running:

```
$ protean server --domain bookshelf
2026-12-22T03:37:13.233088Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=bookshelf.handlers.BookEventHandler
2026-12-22T03:37:13.233182Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=bookshelf.handlers.OrderEventHandler
2026-12-22T03:37:13.233232Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=commands:bookshelf::book:command
2026-12-22T03:37:13.233272Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=commands:bookshelf::order:command
2026-12-22T03:37:13.233308Z [info     ] engine.subscription_started    [protean.server.engine] causation_id= correlation_id= subscription=bookshelf.projections.BookCatalogProjector-bookshelf::book
2026-12-22T03:37:13.233346Z [info     ] engine.outbox_processor_started [protean.server.engine] causation_id= correlation_id= processor=outbox-processor-default-to-default
2026-12-22T03:37:13.233382Z [info     ] engine.started                 [protean.server.engine] broker_subscription_count=0 causation_id= correlation_id= outbox_enabled=True subscription_count=5
```

Each subscription then logs a `subscription.started` line, and the health check server logs the address it listens on.

Each handler gets its own **consumer group** in Redis. This means:

- Each handler maintains its own read position.
- Multiple instances of the same handler can run in parallel (horizontal scaling).
- A slow handler does not block other handlers.
- Failed messages are retried automatically before moving to the DLQ.

## How It All Fits Together

```
              ┌──────────┐
              │   API    │
              │ (FastAPI)│
              └─────┬────┘
                    │ domain.process(command)
              ┌─────▼────┐
              │ Command  │
              │ Handler  │
              └─────┬────┘
                    │ (same transaction as the aggregate)
              ┌─────▼────┐
              │  Outbox  │
              └─────┬────┘
                    │ (outbox processor publishes)
              ┌─────▼────┐
              │  Redis   │
              │ Streams  │
              └───┬───┬──┘
                  │   │ (consumer groups)
         ┌────────┘   └────────┐
   ┌─────▼─────┐         ┌─────▼─────┐
   │  Event    │         │ Projector │
   │  Handler  │         │           │
   └───────────┘         └───────────┘
```

The API returns once the command handler commits. The server runs the event handlers and the projector later.

## Queuing a Command

With `command_processing = "async"`, `domain.process()` stores the command and returns without running the handler:

```
# fragment
def queue_book() -> None:
    # With command_processing = "async", this stores the command and returns
    domain.process(AddBook(title="Gatsby", author="Fitzgerald", price_amount=12.99))
```

Protean stores a queued command in the event store, in the aggregate's command stream. With the outbox on and a stream subscription for the handler, Protean also writes the command to the outbox. The outbox processor publishes the command to Redis Streams, and the server runs the command handler.

This tutorial keeps `command_processing = "sync"`. The API then runs the command handler itself, and a client learns at once when a command fails.

## Verifying Async Processing

Start the server in one terminal and the API in another:

```
# Terminal 1: start the server
$ protean server --domain bookshelf

# Terminal 2: start the API
$ uvicorn bookshelf.api:app --reload

# Terminal 3: add a book
$ curl -X POST http://localhost:8000/books \
  -H "Content-Type: application/json" \
  -d '{"title": "Dune", "author": "Frank Herbert", "price_amount": 15.99}'

# Wait a moment, then check the catalog
$ curl http://localhost:8000/catalog
```

The book appears in the catalog after the server processes the event and the projector updates the projection, all asynchronously.

Testing with Sync Processing

The `[test]` section in `domain.toml` sets both processing modes to `"sync"` and uses the in-memory database, event store and broker, so the tests from Chapter 11 run without Redis, Message DB or the server.

## What We Built

- **Redis** as the message broker and **Message DB** as the event store, configured in `domain.toml`.
- The **outbox pattern** for reliable event delivery.
- **StreamSubscription** with consumer groups, retries, and DLQ.
- The **Protean server** (`protean server`) for async processing.
- An understanding of how events flow from the aggregate through the outbox to Redis Streams to handlers.

The event handlers and projectors now run in the server. In the next chapter, we will add a domain service to validate inventory before confirming orders.

## Next

[Chapter 13: Checking Before You Ship with Domain Services →](https://docs.proteanhq.com/dev/tutorials/bookshelf/13-domain-services/index.md)
