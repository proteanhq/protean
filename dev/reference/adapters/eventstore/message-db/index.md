# Message DB

Message DB is a PostgreSQL-based event store that provides durable, durable event storage. It is built on the [Message DB](https://github.com/message-db/message-db) project and accessed through the [message-db-py](https://pypi.org/project/message-db-py/) Python client.

## Overview

Message DB is designed for:

- **Production environments** requiring durable event storage
- **Event sourcing** with full stream semantics
- **Multi-process deployments** where events must survive restarts
- **Temporal queries** and **causation tracing** at scale

It stores events in a PostgreSQL database using a dedicated schema optimized for append-only stream operations.

## What Message DB guarantees

Message DB declares `EventStoreCapabilities.PRODUCTION | EventStoreCapabilities.CONSUMER_GROUPS`. It writes and reads streams, categories and the whole store, checks expected versions, makes category writes visible in global-position order, and keeps messages across restarts. A category read with `consumer_group_member` and `consumer_group_size` returns only the streams that belong to that member of the group. See [What each event store guarantees](https://docs.proteanhq.com/dev/reference/adapters/eventstore/#what-each-event-store-guarantees) for each flag.

It does not declare `SCHEMA_MANAGEMENT`, because Message DB's own install scripts create its schema.

## Installation

```
pip install message-db-py
```

You also need a running Message DB instance. The easiest way is with Docker:

```
# Using Protean's Docker Compose setup
make up

# Or run the Message DB container directly
docker run -d \
  --name message-db \
  -p 5433:5432 \
  -e POSTGRES_HOST_AUTH_METHOD=trust \
  ethangarofolo/message-db:1.3.1
```

## Configuration

```
[event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL|postgresql://postgres:postgres@localhost:5433/message_store}"
```

`${MESSAGE_DB_URL|...}` reads the URI from the `MESSAGE_DB_URL` environment variable, and uses the value after `|` when it is not set.

### Configuration Options

| Option         | Default  | Description                                              |
| -------------- | -------- | -------------------------------------------------------- |
| `provider`     | Required | Must be `"message_db"` for Message DB                    |
| `database_uri` | Required | PostgreSQL connection string for the Message DB database |

### Connection String Format

```
postgresql://[username]:[password]@[host]:[port]/[database]

# Default for Protean's Docker Compose setup:
postgresql://postgres:postgres@localhost:5433/message_store
```

Note

Message DB typically runs on port **5433** to avoid conflicts with a standard PostgreSQL instance on port 5432. Check your Docker Compose configuration for the correct port.

## Operations

Message DB supports every operation of the `EventStore` service:

| Operation         | Supported | Notes                                 |
| ----------------- | --------- | ------------------------------------- |
| Write events      |           | Append to named streams               |
| Read stream       |           | Read from any position                |
| Read last message |           | Single latest message                 |
| Load aggregate    |           | Event replay with version/time bounds |
| Snapshots         |           | Create and restore                    |
| Causation tracing |           | Full causal chain traversal           |
| Data reset        |           | Truncate all messages (testing)       |

## Monitoring

Inspect event store contents using the CLI:

```
# Read events from a stream
protean events read account-123

# View aggregate event history
protean events history --stream account-123

# Trace a causal chain by correlation ID
protean events trace --correlation-id "corr-abc"

# View stream statistics
protean events stats
```

See [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) for the full CLI reference.

## Limitations

- **Requires PostgreSQL**: Message DB is built on PostgreSQL and requires a running instance with the Message DB extension installed.
- **Separate Database**: Message DB uses its own PostgreSQL database (`message_store`), separate from your application database.
- **Docker Dependency**: The recommended setup uses Docker. Installing Message DB directly on a PostgreSQL instance requires additional setup.

## Related pages

- Learn about [temporal queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md)
- Explore [event sourcing architecture](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md)
- Set up the [`protean events` CLI](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) for monitoring
- Understand [snapshots](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md) for performance optimization
