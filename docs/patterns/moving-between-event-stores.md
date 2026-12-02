# Moving Between Event Stores

## The Problem

An application often starts on one event store and later needs another. A
team builds on the `memory` store, then moves to `sql` to keep events in the
application's database. A later team moves from `sql` to `message_db` to get
consumer groups.

Changing the `[event_store]` provider in `domain.toml` points the domain at an
empty store. Event-sourced aggregates then load as if they were never created,
and every subscription starts again from the first message. The events have to
move with the configuration.

Two parts of the old store must not be copied as they are:

- **Global positions.** Each store numbers its messages across the whole store
  in its own way. The `memory` store starts at 1, and a PostgreSQL sequence can
  leave gaps. A subscription's saved position is a global position, so it has
  no meaning in the new store.
- **Subscription state.** Each subscription keeps its read position in a
  `position-<subscriber>-<category>` stream. A subscription that failed on a
  message also writes `failed-*` and `recovery-*` streams. These records point
  at global positions in the old store.

---

## The Pattern

Copy the events and commands stream by stream, and rebuild the subscription
positions in the new store.

1. Stop the server, and wait until every subscription has processed every
   message.
2. Read the old store in global order, and write each event and command to the
   same stream in the new store, at the same stream position.
3. Point every subscription at the last message in the new store.

Stream positions carry over unchanged, because each stream starts at 0 and has
no gaps in every store. An aggregate's version is its stream position, so
optimistic concurrency keeps working on the copied aggregates.

Once the subscriptions have caught up, they have no messages left to process in
the old store. In the new store, their position is the last message, so they
process only the messages written after the move.

---

## How Protean Supports It

`domain.event_store.read_all("$all")` returns every message in the store in
global order, page by page. It leaves out snapshot rows. A snapshot holds an
aggregate's state at one version, and the repository rebuilds that state from
the copied events.

Each message's metadata holds its stream name, its type and its stream
position. The script writes the message back with
`expected_version=position - 1`. The new store raises `ExpectedVersionError`
when the stream does not already hold every earlier message, so the copy stops
at the first message that would land at a different position.

The script calls `_write_message` on the event store. Protean's own recovery
and dead letter tools write position records through the same method.

---

## Applying the Pattern

The script takes two domains: `source`, configured with the old store, and
`target`, configured with the new store. The script copies stored messages
as they are, so neither domain needs the application's elements registered.

### Copy the events and commands

```python
--8<-- "patterns/moving-between-event-stores/copy_event_store.py:copy"
```

`copy_messages` skips the `position-*`, `failed-*` and `recovery-*` streams.
It keeps the metadata of the last message in each `position-*` stream, to
reuse its shape in the next step. The message ids in the metadata carry over,
so idempotency checks and causation chains still match.

### Move each subscription to the end

```python
--8<-- "patterns/moving-between-event-stores/copy_event_store.py:positions"
```

`move_subscriptions_to_the_end` writes one `Read` message to each position
stream. The message holds the global position of the last message in the new
store.

### Run the move

```python
--8<-- "patterns/moving-between-event-stores/copy_event_store.py:run"
```

Run it from a one-off script or a shell, with the server stopped. This run
moves a SQLite `sql` store to Message DB:

```python
# fragment
from protean import Domain

from myapp.migrate import move_event_store

source = Domain(
    name="MyApp",
    config={"event_store": {"provider": "sql", "database_uri": "sqlite:///myapp.db"}},
)
target = Domain(
    name="MyApp",
    config={
        "event_store": {
            "provider": "message_db",
            "database_uri": "postgresql://message_store@localhost:5433/message_store",
        }
    },
)
source.init(traverse=False)
target.init(traverse=False)
move_event_store(source, target)
```

Then change the application's `[event_store]` configuration to the new store
and start the server.

### Before you run it

- **Create the new store's tables.** For the `sql` store, run
  `protean db setup` or apply the DDL from `protean eventstore ddl`. For
  `message_db`, install Message DB first.
- **Start from an empty store.** A stream that already holds messages fails
  the copy with `ExpectedVersionError`.
- **Clear the dead letter queue.** The script leaves `failed-*` streams behind,
  so replay or purge each failed message in the old store first. See
  [Dead Letter Queues](../guides/server/dead-letter-queues.md).
- **Rebuild snapshots afterwards.** Aggregates with long streams load faster
  from a snapshot. Run `protean snapshot create` against the new store. See
  [`protean snapshot`](../reference/cli/data/snapshot.md).

---

## Anti-Patterns

### Copying the subscription position streams

A copied `position-*` stream holds a global position from the old store. When
the new store numbers its messages differently, the subscription skips
messages or processes them twice.

### Moving while the server runs

A handler that writes during the copy adds a message to the old store after
the script has read past it. The new store never receives that message.

### Copying a store with failed messages

A subscription that resumes in the new store has no `failed-*` record of the
messages it could not process. Those messages stay unprocessed.

---

## When Not to Use

- **A new application with no events yet.** Change the configuration and
  start.
- **Moving one database's data to another database with the same store.** Copy
  the database with its own tools, such as `pg_dump`. Every position stays the
  same, so the subscriptions need no change.

---

## Summary

| Part of the old store | What the script does |
|-----------------------|----------------------|
| Events and commands | Copies them to the same stream, at the same stream position |
| Message ids and metadata | Copies them unchanged |
| Snapshots | Leaves them behind. Rebuild with `protean snapshot create` |
| `position-*` streams | Writes one new `Read` message at the new store's last global position |
| `failed-*` and `recovery-*` streams | Leaves them behind. Clear the dead letter queue first |
