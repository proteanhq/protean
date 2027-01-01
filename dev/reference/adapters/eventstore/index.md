# Event Stores

The Event Store port provides persistence for domain events and commands in event-sourced systems. The event store holds the event stream that is the source of truth for event-sourced aggregates. It also carries the internal messages between the parts of a Protean-based application.

## Overview

An event store is fundamentally an append-only log. Events are written to named streams and read back in order. Protean's event store, `domain.event_store`, provides these features:

- **Stream writes**: Append events and commands to named streams
- **Stream reads**: Read messages from streams by position
- **Aggregate loading**: Reconstitute event-sourced aggregates by replaying events
- **Temporal queries**: Load an aggregate at a specific version or point in time
- **Snapshots**: Create and restore aggregate snapshots for performance
- **Causation tracing**: Traverse causal chains to understand how events triggered other events

## Available Event Stores

### Memory

The `memory` event store is the default. It stores events in Python data structures and requires no external services. Ideal for development, testing, and prototyping.

- **No external dependencies**
- All data is lost on process restart
- Each process has its own store, so `protean server` cannot read events that a separate web process wrote
- Full interface compliance, same API as production event stores

### Message DB

[Message DB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md) is a PostgreSQL-based event store that provides durable event storage with SQL-based stream operations.

- **Requires**: PostgreSQL with the Message DB extension
- Persistent, durable storage
- Suitable for production use

### SQL

The [SQL event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md) keeps events and snapshots in tables on a SQLite file or a PostgreSQL database, through SQLAlchemy.

- **Requires**: the `sqlite` or `postgresql` extra
- Persistent, durable storage
- Without a `database_uri`, it shares the `default` database. Inside a Unit of Work its writes commit with the Unit of Work, and outside one each write commits at once
- `protean db setup` creates its tables
- No consumer groups

## What each event store guarantees

Each event store declares the guarantees it makes as an `EventStoreCapabilities` flag on its `capabilities` property. After `domain.init()`, check one guarantee with `EventStoreCapabilities.DURABLE in domain.event_store.capabilities`.

| Flag                    | What the store promises                                                                                                                                                                      |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `WRITE`                 | It appends a message and returns the message's position in the stream, or `None` for a message it holds until the Unit of Work commits.                                                      |
| `READ_STREAM`           | It reads one stream by stream position.                                                                                                                                                      |
| `READ_CATEGORY`         | It reads every stream of a category by global position, from the given position inclusive ([ADR-0024](https://docs.proteanhq.com/dev/adr/0024-event-store-read-position-contract/index.md)). |
| `READ_ALL`              | It reads the whole store by global position, from the given position inclusive.                                                                                                              |
| `EXPECTED_VERSION`      | A write with a stale expected version raises `ExpectedVersionError` and writes nothing.                                                                                                      |
| `CATEGORY_COMMIT_ORDER` | Writes to one category become visible in global-position order ([ADR-0025](https://docs.proteanhq.com/dev/adr/0025-all-subscription-gap-safety/index.md)).                                   |
| `CONSUMER_GROUPS`       | It can split a category read across the members of a consumer group. `protean server` does not use these groups: each of its event store subscriptions reads the whole category.             |
| `DURABLE`               | Messages survive a process restart.                                                                                                                                                          |
| `SCHEMA_MANAGEMENT`     | It creates and drops its own tables.                                                                                                                                                         |

Named sets group the common combinations:

| Set          | Flags                                                       |
| ------------ | ----------------------------------------------------------- |
| `BASIC`      | `WRITE`, `READ_STREAM`, `READ_CATEGORY`, `READ_ALL`         |
| `CONSISTENT` | `BASIC` plus `EXPECTED_VERSION` and `CATEGORY_COMMIT_ORDER` |
| `PRODUCTION` | `CONSISTENT` plus `DURABLE`                                 |

The built-in stores declare:

- **Memory**: `CONSISTENT`. The memory store keeps messages in process memory, so it does not declare `DURABLE`. One lock covers the expected-version check and the append, and a write is visible at once, so `EXPECTED_VERSION` and `CATEGORY_COMMIT_ORDER` hold for concurrent writers in one process.
- **Message DB**: `PRODUCTION | CONSUMER_GROUPS`. See [Message DB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/#what-message-db-guarantees) for the flag it leaves out.
- **SQL**: `PRODUCTION | SCHEMA_MANAGEMENT`. See [SQL event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/#what-the-sql-event-store-guarantees) for the flag it leaves out.

An event store written outside Protean must define `capabilities`. Creating an instance of a subclass that does not define it raises `TypeError`.

## Configuration

Event stores are configured in the `[event_store]` section of your domain configuration:

```
# Default: in-memory event store
[event_store]
provider = "memory"
```

For production, point it at Message DB instead:

```
[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://message_store@localhost:5433/message_store}"
```

See [Environment variables](https://docs.proteanhq.com/dev/reference/configuration/#environment-variables) for the `${NAME|default}` syntax.

### Configuration Options

| Option         | Default    | Description                                                                                      |
| -------------- | ---------- | ------------------------------------------------------------------------------------------------ |
| `provider`     | `"memory"` | Event store provider (`memory`, `message_db` or `sql`)                                           |
| `database_uri` | —          | Connection string. Message DB requires it. A SQL store without it shares the `default` database. |

## Core Operations

Repositories write an aggregate's events to the store, so application code does not call it to persist an aggregate. These guides show how to use the store in code:

- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): Raise the events that a repository writes
- [Reading events](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/#reading-events): Read a stream through `domain.event_store`
- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): Load an aggregate at a past version or time
- [Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md): Create snapshots from Python or the CLI
- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Trace the causes and effects of a message

## Monitoring

Inspect the event store with the [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) commands.

## Related pages

- Learn about [Message DB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md) for production event storage
- Learn about [event sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md)
- Write an [event-store adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) for a store Protean does not support yet
