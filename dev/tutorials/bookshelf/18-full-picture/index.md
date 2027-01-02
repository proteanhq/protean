# Chapter 18: The Full Picture

We have built a complete online bookstore from scratch. Let's step back and see the full architecture, review what we built, and look at where to go from here.

## Architecture Overview

```
                              ┌──────────────┐
                              │   FastAPI    │
                              │  Endpoints   │
                              └──────┬───────┘
                                     │
                  ┌──────────────────┼──────────────────┐
                  │                  │                  │
          domain.process()    domain.view_for()     domain.view_for()
          (Commands)          (BookCatalog)         (StorefrontView)
                  │                  │                  │
                  ▼                  ▼                  ▼
           ┌──────────┐      ┌──────────┐       ┌──────────┐
           │ Command  │      │Projection│       │Projection│
           │ Handlers │      │(Read DB) │       │(Read DB) │
           └────┬─────┘      └──────────┘       └──────────┘
                │
           ┌────▼─────┐
           │Aggregates│
           │  (Book,  │
           │  Order,  │
           │Inventory,│
           │Shipment) │
           └────┬─────┘
                │ raise_() events
           ┌────▼─────┐
           │  Outbox   │──────► Redis Streams
           └──────────┘              │
                              ┌──────┼──────┐
                              │      │      │
                         ┌────▼─┐ ┌──▼───┐ ┌▼────────┐
                         │Event │ │Proj- │ │Process  │
                         │Handl.│ │ectors│ │Manager  │
                         └──────┘ └──────┘ └─────────┘
```

## Everything We Built

### Domain Elements

| Element          | Count | Examples                                                                                 |
| ---------------- | ----- | ---------------------------------------------------------------------------------------- |
| Aggregates       | 4     | Book, Order, Inventory, Shipment                                                         |
| Entities         | 1     | OrderItem                                                                                |
| Value Objects    | 2     | Money, Address                                                                           |
| Commands         | 8+    | AddBook, PlaceOrder, ConfirmOrder, ShipOrder, ReserveInventory, CreateShipment, ...      |
| Events           | 6+    | BookAdded, OrderConfirmed, OrderShipped, InventoryReserved, ShipmentFailed, ...          |
| Command Handlers | 4+    | BookCommandHandler, OrderCommandHandler, InventoryCommandHandler, ShipmentCommandHandler |
| Event Handlers   | 3     | BookEventHandler, OrderEventHandler, BookReportHandler                                   |
| Projections      | 3     | BookCatalog, BookReport, StorefrontView                                                  |
| Projectors       | 2     | BookCatalogProjector, StorefrontProjector                                                |
| Domain Services  | 1     | OrderFulfillmentService                                                                  |
| Process Managers | 1     | OrderFulfillmentPM                                                                       |
| Subscribers      | 1     | BookSupplyWebhookSubscriber                                                              |

### How an Order Is Confirmed and Shipped

1. `ConfirmOrder` reaches `OrderCommandHandler`. The handler loads the order and the inventory records for its titles, and `OrderFulfillmentService` checks the stock. If it is short, the command fails and the order stays `PENDING`.
1. If the stock is there, the handler saves the order alone, as `CONFIRMED`. `OrderConfirmed` lists each title once, with its total quantity.
1. `OrderFulfillmentPM` starts on `OrderConfirmed` and sends one `ReserveInventory` per title. `InventoryCommandHandler` reserves the stock, skipping an order it has already reserved for.
1. When every title is reserved, the process manager sends `CreateShipment`. A shipment that is created completes the order. A shipment that fails releases the stock and cancels the order.

Each step changes one aggregate.

### CLI Commands

| Command                        | Purpose                                       | Where                                                                                                           |
| ------------------------------ | --------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `protean shell`                | Interactive exploration                       | Chapter 1                                                                                                       |
| `protean db setup`             | Create database tables                        | Chapter 8                                                                                                       |
| `protean db drop`              | Drop database tables                          | Chapter 8                                                                                                       |
| `protean db truncate`          | Clear all data                                | Chapter 8                                                                                                       |
| `protean server`               | Start async processing engine                 | Chapter 12                                                                                                      |
| `protean events trace`         | Trace message causation chains                | [Message tracing guide](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) |
| `protean dlq list`             | List dead-letter queue entries                | [Dead-letter queues guide](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)            |
| `protean dlq inspect`          | Inspect a failed message                      | [Dead-letter queues guide](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)            |
| `protean dlq replay`           | Replay a failed message                       | [Dead-letter queues guide](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)            |
| `protean dlq replay-all`       | Replay every failed message of a subscription | [Dead-letter queues guide](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)            |
| `protean dlq purge`            | Remove unrecoverable messages                 | [Dead-letter queues guide](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)            |
| `protean subscriptions status` | Check handler health                          | [Monitoring guide](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md)                            |
| `protean observatory`          | Real-time monitoring dashboard                | [Monitoring guide](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md)                            |

### CQRS Patterns Applied

| Pattern                   | How We Used It                                                               |
| ------------------------- | ---------------------------------------------------------------------------- |
| Command/Query Separation  | Commands change state via `domain.process()`; `view_for()` reads projections |
| Event-Driven Side Effects | Events trigger inventory, notifications, projections                         |
| Read Model Projections    | BookCatalog, BookReport, StorefrontView                                      |
| Outbox Pattern            | Reliable event delivery via Redis                                            |
| Anti-Corruption Layer     | Subscriber translates external data                                          |
| Domain Services           | Check stock across Order and Inventory before confirming an order            |
| Process Manager / Saga    | Multi-step fulfillment with compensation                                     |

## Production Configuration Reference

A complete `domain.toml` for production. It reads every connection string from the environment and adds priority lanes to the Chapter 12 configuration:

```
event_processing = "async"
command_processing = "sync"

[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[brokers.default]
provider = "redis"
URI = "${REDIS_URL}"

[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"

[outbox]
enabled = true

[server]
default_subscription_type = "stream"
messages_per_tick = 100

[server.priority_lanes]
enabled = true

[server.stream_subscription]
blocking_timeout_ms = 100
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

## Running the Complete System

```
# 1. Start infrastructure
docker run -d --name bookshelf-db -e POSTGRES_DB=bookshelf -e POSTGRES_PASSWORD=postgres -p 5432:5432 postgres:15
docker run -d --name bookshelf-redis -p 6379:6379 redis:7-alpine
docker run -d --name bookshelf-message-db -p 127.0.0.1:5433:5432 \
  -e POSTGRES_HOST_AUTH_METHOD=trust ethangarofolo/message-db:1.3.1

# 2. Point the domain at the services
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/bookshelf
export REDIS_URL=redis://localhost:6379/0
export MESSAGE_DB_URL=postgresql://message_store@localhost:5433/message_store

# 3. Set up the database
protean db setup --domain bookshelf

# 4. Start the async processing server
protean server --domain bookshelf &

# 5. Start the API
uvicorn bookshelf.api:app --port 8000 &

# 6. Start the observatory (optional)
protean observatory --domain bookshelf --port 9000 &
```

## Where to Go from Here

### Operating the system

These how-to guides cover the work after the application runs on the server:

- **[Message tracing](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)**: Follow a command through every message it caused
- **[Dead-letter queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)**: Find, fix, and replay the messages a handler could not process
- **[Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md)**: Watch subscription lag, dead-letter queues, and projections
- **[Priority lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md)**: Run a bulk import without delaying production traffic

### Event Sourcing

Store events as the source of truth instead of snapshots. The **[Event Sourcing Tutorial](https://docs.proteanhq.com/dev/tutorials/fidelis/index.md)** is a comprehensive 18-chapter guide that builds a banking platform, covering temporal queries, snapshots, event upcasting, and more.

### Going further

- **[Guides](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md)**: Detailed coverage of each domain element
- **[Architecture](https://docs.proteanhq.com/dev/concepts/architecture/ddd/index.md)**: DDD, CQRS, and Event Sourcing theory
- **[Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md)**: Database, broker, cache, and event store adapters
- **[Patterns](https://docs.proteanhq.com/dev/patterns/index.md)**: Aggregate sizing, idempotent handlers, validation layering
- **[CLI Reference](https://docs.proteanhq.com/dev/reference/cli/index.md)**: All command-line tools

### Application Services

This tutorial used **Commands and Command Handlers** to reach the aggregates. **Application Services** are another way. They receive requests directly and coordinate the domain logic, without explicit command objects, and a domain can use both. To build with application services, read [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) and then the [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md).

______________________________________________________________________

You have built a complete CQRS system with Protean. The bookstore processes events asynchronously, validates business rules across aggregates, and integrates with external systems.

______________________________________________________________________
