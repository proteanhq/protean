# Event Store Setup

<span class="pathway-tag pathway-tag-es">ES</span>

Event-sourced aggregates need somewhere to append their events and read them
back. Here is how to choose an event store, configure it, and operate it. For
the conceptual background, see
[Event Sourcing](../../concepts/architecture/event-sourcing.md).

---

## Choosing a provider

| Provider | Use case | External dependency |
|----------|----------|:-------------------:|
| `memory` | Development, testing, prototyping | None |
| `message_db` | Production, durable storage | PostgreSQL + Message DB |
| `sql` | Production, durable storage without a database extension | A SQLite file or PostgreSQL |

All three providers implement the same interface. Your domain code is
identical regardless of provider.

Use `memory` in development and tests. It keeps events in process memory, so
they are lost when the process stops.

Use `message_db` when you can install Message DB in a PostgreSQL database.
Message DB is a schema of PostgreSQL functions. It supports consumer groups,
which split a category's messages across several readers, for code that reads
the store directly. `protean server` reads each category with one subscription
and does not use them.

Use `sql` when you want durable events on the database your application
already uses, with nothing to install in it. It runs on a SQLite file or a
PostgreSQL database and does not support consumer groups. On SQLite, one write
runs at a time. An API process and a server process on one file wait for each
other's writes. `protean new` offers `sql` for a project whose database is SQLite or
PostgreSQL.

---

## Configuration

### In-memory (default)

No configuration needed. The in-memory event store is the default when no
`[event_store]` section is present:

```toml
[event_store]
provider = "memory"
```

### Message DB (production)

Message DB runs on PostgreSQL. Install it with Docker:

```bash
docker run -d -p 5433:5432 ethangarofolo/message-db:1.3.1
```

Then configure:

```toml
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

Use environment variable substitution for production:

```toml
[production.event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"
```

### SQL (SQLite or PostgreSQL)

The `sql` event store needs the `sqlite` or `postgresql` extra. It runs in one
of two modes.

**Shared mode:** without a `database_uri`, the store keeps its tables in the
`default` database and writes on the Unit of Work's connection. Events written
inside a Unit of Work commit or roll back with the rows that Unit of Work
writes to the `default` database. A write outside a Unit of Work commits at
once:

```toml
--8<-- "guides/change-state/event-store-setup/sql_shared.toml"
```

**Separate mode:** with a `database_uri`, the store opens its own connection
and commits each write at once. On PostgreSQL the URI can name the
application's database or another one. On SQLite it must name a different
file from the application's, because SQLite allows one writer per file:

```toml
--8<-- "guides/change-state/event-store-setup/sql_own_database.toml"
```

The store keeps events in a `messages` table and snapshots in a `snapshots`
table. In development and tests, `protean db setup` creates them with your
other tables. In production, print their SQL with `protean eventstore ddl` and
apply it with your database tooling:

```bash
protean eventstore ddl --domain=myapp > event_store.sql
```

In shared mode, the `default` provider's metadata also holds both tables, so a
migration that Alembic writes for the `default` database creates them.

See [SQL event store](../../reference/adapters/eventstore/sql.md) for the
options, and [`protean eventstore ddl`](../../reference/cli/data/eventstore.md#protean-eventstore-ddl)
for the command's options. To copy an application's events from one store to
another, see [Moving Between Event Stores](../../patterns/moving-between-event-stores.md).

---

## Marking aggregates as event-sourced

Only aggregates marked with `event_sourced=True` use the event store
for persistence:

```python
--8<-- "guides/change-state/event-store-setup/001/domain.py:account"
```

Non-event-sourced aggregates continue to use the database provider
as usual. You can mix both patterns in the same domain.

---

## Reading events

### CLI

```bash
# Read events from a specific aggregate instance
protean events read "myapp::account-acc-001" --domain=myapp

# Read from a category stream (all accounts)
protean events read "myapp::account" --limit=10 --domain=myapp

# Include event payloads
protean events read "myapp::account-acc-001" --data --domain=myapp

# Domain-wide statistics
protean events stats --domain=myapp

# Search by event type
protean events search --type=Deposited --domain=myapp
```

### Programmatic

```python
--8<-- "guides/change-state/event-store-setup/001/domain.py:read"
```

Both `read` and `read_all` return events and commands only. When a read spans
snapshot streams (`$all`, or a `:snapshot-` stream), the event store skips the
snapshot rows. As a result, you never get a snapshot back where you expect an
event.

---

## Stream naming conventions

Protean generates stream names automatically:

| Stream type | Pattern | Example |
|-------------|---------|---------|
| Instance | `{domain}::{category}-{id}` | `myapp::account-acc-001` |
| Category | `{domain}::{category}` | `myapp::account` |
| Command | `{domain}::{category}:command-{id}` | `myapp::account:command-acc-001` |
| Snapshot | `{domain}::{category}:snapshot-{id}` | `myapp::account:snapshot-acc-001` |

The category is derived from the aggregate class name (lowercased,
underscored).

---

## Temporal queries

Event-sourced aggregates support time-travel queries:

```python
--8<-- "guides/change-state/event-store-setup/001/domain.py:datetime_import"
--8<-- "guides/change-state/event-store-setup/001/domain.py:temporal"
```

See [Temporal Queries](./temporal-queries.md) for the full guide.

---

## Snapshots

For aggregates with many events, snapshots optimize load times by
storing periodic state checkpoints. See [Snapshots](./snapshots.md).

---

!!! seealso "See also"
    - [Event Store Reference](../../reference/adapters/eventstore/index.md):
      Provider configuration details.
    - [Message DB Reference](../../reference/adapters/eventstore/message-db.md):
      Message DB-specific setup and options.
    - [Causation Tracing](../observability/correlation-and-causation.md):
      Tracing causal chains through the event store.
