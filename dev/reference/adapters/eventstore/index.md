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
| `CONSUMER_GROUPS`       | It can split a category read across the members of a consumer group.                                                                                                                         |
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

The examples below build on one another. They use a small banking domain with an event-sourced `Account`.

### Writing Events

Events are written to streams by the framework as part of aggregate persistence. You do not typically call the event store directly:

```
from datetime import UTC, datetime

from protean import Aggregate, Command, CommandHandler, Domain, Event, apply, handle
from protean.fields import Float, Identifier

domain = Domain(name="Banking")


class Opened(Event, part_of="Account"):
    account_id: Identifier(required=True)


class Deposited(Event, part_of="Account"):
    account_id: Identifier(required=True)
    amount: Float(required=True)


class Account(Aggregate, event_sourced=True):
    balance: Float(default=0.0)

    @classmethod
    def open(cls):
        account = cls._create_new()
        account.raise_(Opened(account_id=account.id))
        return account

    @apply
    def opened(self, event: Opened):
        self.id = event.account_id
        self.balance = 0.0

    @apply
    def deposited(self, event: Deposited):
        self.balance += event.amount

    def deposit(self, amount):
        self.raise_(Deposited(account_id=self.id, amount=amount))


class Deposit(Command, part_of=Account):
    account_id: Identifier(identifier=True)
    amount: Float(required=True)


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(Deposit)
    def deposit(self, command: Deposit):
        repo = domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(command.amount)
        repo.add(account)


domain.init()

with domain.domain_context():
    account = Account.open()
    account.deposit(100.0)
    account.deposit(50.0)

    # Persisting the aggregate writes its three events to the event store
    domain.repository_for(Account).add(account)
```

When the aggregate is persisted, Protean writes the raised events to the event store automatically.

### Reading Streams

Read through `domain.event_store`. Each aggregate instance has its own stream, named after the aggregate's stream category and its identifier. For the account above, the stream is `banking::account-<id>`.

```
# An aggregate's stream is "<stream category>-<identifier>"
stream = f"{Account.meta_.stream_category}-{account.id}"

with domain.domain_context():
    store = domain.event_store

    # Read from the beginning of a stream
    messages = store.read(stream)

    # Read from a specific position
    later = store.read(stream, position=1)

    # Read the last message in a stream
    last = store.read_last_message(stream)
```

Positions count from 0, so `position=1` skips the first event.

### Temporal Queries

Load an event-sourced aggregate at a specific version or point in time:

```
with domain.domain_context():
    # Versions count from 0: version 0 is the state after the first event
    opened = domain.event_store.load_aggregate(Account, account.id, at_version=0)

    # Load as of a point in time
    current = domain.event_store.load_aggregate(
        Account, account.id, as_of=datetime.now(UTC)
    )
```

See [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md) for the full guide.

### Snapshots

Snapshots cache aggregate state to avoid replaying long event streams:

```
with domain.domain_context():
    # Create a snapshot for one aggregate
    created = domain.event_store.create_snapshot(Account, account.id)

    # Create snapshots for all instances of an aggregate type
    count = domain.event_store.create_snapshots(Account)
```

`create_snapshot` returns `True` when it wrote a snapshot. `create_snapshots` returns the number of aggregates it snapshotted.

### Causation Tracing

Trace the causal chain of events to understand how one message led to another. `trace_causation` and `trace_effects` take a message id. `build_causation_tree` takes a correlation id:

```
with domain.domain_context():
    domain.process(Deposit(account_id=account.id, amount=25.0), asynchronous=False)
    event = domain.event_store.read_last_message(stream)

    # Walk up from an event to the command that caused it
    chain = domain.event_store.trace_causation(event.metadata.headers.id)

    # Find everything the command caused
    effects = domain.event_store.trace_effects(chain[0].metadata.headers.id)

    # Build the full tree for the event's correlation id
    tree = domain.event_store.build_causation_tree(event.metadata.domain.correlation_id)
```

Here `chain` holds the `Deposit` command and then the `Deposited` event, and `effects` holds the `Deposited` event.

See [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) for the full guide.

## Monitoring

Use the `protean events` CLI to inspect event store contents:

```
# Read from a stream
protean events read "banking::account-<id>" --domain=my_domain

# View aggregate history
protean events history --aggregate=Account --id=<id> --domain=my_domain

# Trace a causal chain
protean events trace "<correlation-id>" --domain=my_domain
```

See [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) for the full CLI reference.

## Related pages

- Learn about [Message DB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md) for production event storage
- Explore [temporal queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md)
- Learn about [event sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md)
- Set up the [`protean events` CLI](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md) for monitoring
- Write an [event-store adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) for a store Protean does not support yet
