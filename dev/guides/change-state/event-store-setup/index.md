# Event Store Setup

ES

Event-sourced aggregates need somewhere to append their events and read them back. Here is how to choose an event store, configure it, and operate it. For the conceptual background, see [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md).

______________________________________________________________________

## Choosing a provider

| Provider     | Use case                                                 | External dependency         |
| ------------ | -------------------------------------------------------- | --------------------------- |
| `memory`     | Development, testing, prototyping                        | None                        |
| `message_db` | Production, durable storage                              | PostgreSQL + Message DB     |
| `sql`        | Production, durable storage without a database extension | A SQLite file or PostgreSQL |

All three providers implement the same interface. Your domain code is identical regardless of provider.

Use `memory` in development and tests. It keeps events in process memory, so they are lost when the process stops.

Use `message_db` when you can install Message DB in a PostgreSQL database. Message DB is a schema of PostgreSQL functions. It supports consumer groups, which split a category's messages across several readers, for code that reads the store directly. `protean server` reads each category with one subscription and does not use them.

Use `sql` when you want durable events on the database your application already uses, with nothing to install in it. It runs on a SQLite file or a PostgreSQL database and does not support consumer groups. On SQLite, one write runs at a time. An API process and a server process on one file wait for each other's writes. `protean new` offers `sql` for a project whose database is SQLite or PostgreSQL.

______________________________________________________________________

## Configuration

### In-memory (default)

No configuration needed. The in-memory event store is the default when no `[event_store]` section is present:

```
[event_store]
provider = "memory"
```

### Message DB (production)

Message DB runs on PostgreSQL. Install it with Docker:

```
docker run -d -p 5433:5432 ethangarofolo/message-db:1.3.1
```

Then configure:

```
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

Use environment variable substitution for production:

```
[production.event_store]
provider = "message_db"
database_uri = "${MESSAGE_DB_URL}"
```

### SQL (SQLite or PostgreSQL)

The `sql` event store needs the `sqlite` or `postgresql` extra. It runs in one of two modes.

**Shared mode:** without a `database_uri`, the store keeps its tables in the `default` database and writes on the Unit of Work's connection. Events written inside a Unit of Work commit or roll back with the rows that Unit of Work writes to the `default` database. A write outside a Unit of Work commits at once:

```
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///myapp.db"

[event_store]
provider = "sql"
```

**Separate mode:** with a `database_uri`, the store opens its own connection and commits each write at once. On PostgreSQL the URI can name the application's database or another one. On SQLite it must name a different file from the application's, because SQLite allows one writer per file:

```
[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL}"

[event_store]
provider = "sql"
database_uri = "${SQL_EVENT_STORE_URL}"
```

The store keeps events in a `messages` table and snapshots in a `snapshots` table. In development and tests, `protean db setup` creates them with your other tables. In production, print their SQL with `protean eventstore ddl` and apply it with your database tooling:

```
protean eventstore ddl --domain=myapp > event_store.sql
```

In shared mode, the `default` provider's metadata also holds both tables, so a migration that Alembic writes for the `default` database creates them.

See [SQL event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md) for the options, and [`protean eventstore ddl`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-ddl) for the command's options. To copy an application's events from one store to another, see [Moving Between Event Stores](https://docs.proteanhq.com/dev/patterns/moving-between-event-stores/index.md).

______________________________________________________________________

## Marking aggregates as event-sourced

Only aggregates marked with `event_sourced=True` use the event store for persistence:

```
class AccountOpened(Event, part_of="Account"):
    account_id = Identifier(required=True)


class Deposited(Event, part_of="Account"):
    amount = Float(required=True)


class Account(Aggregate, event_sourced=True):
    balance = Float(default=0.0)

    @classmethod
    def open(cls, account_id):
        account = cls(id=account_id)
        account.raise_(AccountOpened(account_id=account_id))
        return account

    def deposit(self, amount):
        self.raise_(Deposited(amount=amount))

    # The first event sets every field: replay starts from a blank aggregate
    @apply
    def on_opened(self, event: AccountOpened):
        self.id = event.account_id
        self.balance = 0.0

    @apply
    def on_deposited(self, event: Deposited):
        self.balance += event.amount
```

Non-event-sourced aggregates continue to use the database provider as usual. You can mix both patterns in the same domain.

______________________________________________________________________

## Reading events

### CLI

```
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

```
def read_account_events():
    store = domain.event_store

    # Read from beginning of stream
    messages = store.read("myapp::account-acc-001")

    # Read from a specific position
    later = store.read("myapp::account-acc-001", position=5)

    # Read last message
    last = store.read_last_message("myapp::account-acc-001")

    # Page through a whole stream without a size cap. `read_all` is a generator
    # that reads in `page_size` batches until the stream is exhausted, so it is
    # safe to iterate a store larger than a single `read` returns.
    deposited = 0.0
    for message in store.read_all("myapp::account", page_size=1000):
        deposited += message.data.get("amount", 0.0)  # handle each message

    return messages, later, last, deposited
```

Both `read` and `read_all` return events and commands only. When a read spans snapshot streams (`$all`, or a `:snapshot-` stream), the event store skips the snapshot rows. As a result, you never get a snapshot back where you expect an event.

______________________________________________________________________

## Stream naming conventions

Protean generates stream names automatically:

| Stream type | Pattern                              | Example                           |
| ----------- | ------------------------------------ | --------------------------------- |
| Instance    | `{domain}::{category}-{id}`          | `myapp::account-acc-001`          |
| Category    | `{domain}::{category}`               | `myapp::account`                  |
| Command     | `{domain}::{category}:command-{id}`  | `myapp::account:command-acc-001`  |
| Snapshot    | `{domain}::{category}:snapshot-{id}` | `myapp::account:snapshot-acc-001` |

The category is derived from the aggregate class name (lowercased, underscored).

______________________________________________________________________

## Temporal queries

Event-sourced aggregates support time-travel queries:

```
from datetime import UTC, datetime

def account_history(account_id):
    repo = domain.repository_for(Account)

    # Load at a specific version
    at_version = repo.get(account_id, at_version=5)

    # Load state as of a point in time
    as_of = repo.get(account_id, as_of=datetime(2024, 6, 15, 12, 0, tzinfo=UTC))

    return at_version, as_of
```

See [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md) for the full guide.

______________________________________________________________________

## Snapshots

For aggregates with many events, snapshots optimize load times by storing periodic state checkpoints. See [Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md).

______________________________________________________________________

See also

- [Event Store Reference](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md): Provider configuration details.
- [Message DB Reference](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md): Message DB-specific setup and options.
- [Causation Tracing](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Tracing causal chains through the event store.
