# `protean eventstore`

The `protean eventstore` command group inspects and maintains the event store. `verify` runs a read-only integrity check, `ddl` prints the SQL that creates the `sql` event store's tables, and `prune` deletes the events of the `sql` event store that snapshots cover and every subscription has read.

All commands accept a `--domain` option to specify the domain module path (defaults to the current directory).

## Commands

| Command                     | Description                                                                                |
| --------------------------- | ------------------------------------------------------------------------------------------ |
| `protean eventstore verify` | Check the event store's internal consistency                                               |
| `protean eventstore ddl`    | Print the SQL that creates the `sql` event store's tables                                  |
| `protean eventstore prune`  | Delete the `sql` event store's events that snapshots cover and every subscription has read |

## `protean eventstore verify`

Reads every message in the store once and reports any violation of its internal invariants. It then asks the store for the name of every snapshot stream and reads each one that was not among those messages. A store such as `sql` keeps snapshots apart from its messages. The check covers a snapshot whose aggregate stream holds no events. The message and stream counts leave out snapshot streams on every adapter. The command mutates nothing and works against any adapter (memory, MessageDB, sql).

A snapshot stream has a name such as `shop::order:snapshot-1`, where `shop::order` is the stream category. On the memory and Message DB stores, `verify` checks and counts `shop::snapshot-1`, a stream of an aggregate named `Snapshot`, as an event stream. The `sql` store keeps that stream with its snapshots, so `verify` reports it as `malformed_snapshot`.

```
protean eventstore verify --domain=my_domain
```

It checks these invariants:

- **Rows are well-formed.** Every message carries its `id`, `stream_name`, and `position`. Every message outside a snapshot stream also has a body that is a JSON object. Message DB allows a NULL `data` column, or one holding an array, string or number, so `verify` reports such a row as `malformed_message`. An empty object is a valid body.
- **Position is gapless.** Each stream's `position` runs from 0 without gaps. A stream that [`prune`](#protean-eventstore-prune) has trimmed breaks this invariant.
- **Global position is strictly increasing.** `global_position` increases store-wide across every message.
- **Message ids are unique.** No message id appears twice.
- **Snapshots are well-formed and do not run ahead.** Each snapshot stream carries an integer `_version` that stays at or below the head position of its aggregate stream.

A corrupt row is reported, not skipped: a missing field, a NULL or non-object body or a malformed snapshot becomes a violation rather than a silent pass.

**Options**

| Option     | Description                                | Default                 |
| ---------- | ------------------------------------------ | ----------------------- |
| `--domain` | Domain module path                         | `.` (current directory) |
| `--json`   | Emit the result as the shared CLI envelope | Off                     |

## Output

A clean store prints a one-line summary and exits 0:

```
Event store is consistent: 42 message(s) across 7 stream(s), 0 violations.
```

Both counts leave out snapshots, on every event store. The same holds for `message_count` and `stream_count` in the JSON output and in the `IntegrityReport` that `domain.event_store.verify()` returns.

When `verify` finds a violation, it prints a table naming each violation and exits 1:

```
       Event store integrity violations
┏━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Kind          ┃ Stream          ┃ Position ┃ Detail                      ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ position_gap  │ test::user-abc  │        2 │ Stream 'test::user-abc'     │
│               │                 │          │ jumps to position 2;        │
│               │                 │          │ expected 1.                 │
└───────────────┴─────────────────┴──────────┴─────────────────────────────┘

1 violation(s) across 2 message(s) and 1 stream(s).
```

## JSON output

With `--json`, the command emits the shared CLI result envelope. The report is under `data`, with the violation list under `data.violations`:

The command serializes with sorted keys, so real output is alphabetized:

```
{
  "data": {
    "message_count": 42,
    "ok": true,
    "stream_count": 7,
    "violations": []
  },
  "diagnostics": [],
  "status": "pass",
  "version": "0.1.0"
}
```

Each violation carries a stable `kind` (`malformed_message`, `duplicate_message_id`, `position_gap`, `non_monotonic_global_position`, `malformed_snapshot`, or `snapshot_ahead_of_stream`), the `stream` and `position` it was found at (either may be `null`), and a human-readable `detail`.

## Exit codes

| Code | Meaning                                                                                                                                                |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 0    | The store is consistent.                                                                                                                               |
| 1    | At least one violation was found.                                                                                                                      |
| 2    | Usage or environment error: no or unloadable domain (under `--json` only), or an event store the command cannot connect to (with or without `--json`). |

Without `--json`, a domain that fails to load aborts with exit 1, the same as every other `protean` command. In human mode, exit 1 therefore covers both a real violation and a domain load error. Use `--json` when a script needs to tell the two apart.

When the command cannot connect to the event store, it exits 2 in both modes. Under `--json`, stdout holds one envelope with `status` set to `error` and the connection error under `data.error`. Without `--json`, the command prints the connection error as one line on stderr.

## `protean eventstore ddl`

Prints the statements that create the [`sql` event store's](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md) `messages` and `snapshots` tables, and runs none of them. Apply the output to a production database with your own tooling. `protean db setup` creates the same tables in development and tests.

The output holds a `CREATE TABLE` for each table and a `CREATE INDEX` for `ix_messages_category_global_position`. The unique constraints `uq_messages_stream_position` and `uq_messages_id` are part of the `CREATE TABLE` for `messages`. On PostgreSQL, the output also holds a `CREATE SEQUENCE` for each sequence a column uses that `CREATE TABLE` does not create. The `global_position` identity column creates its own sequence, so the tables use no such sequence.

The command loads the domain, which connects to each database in `databases`. When one of them is unreachable, the command exits 1. A store with its own `database_uri` needs no connection, so the command prints its statements also when that database is unreachable. By default it compiles for the store's database and uses the store's schema.

```
protean eventstore ddl --domain=my_domain

# PostgreSQL statements for the tables in schema "events"
protean eventstore ddl --dialect postgresql --schema events --domain=my_domain
```

With `--dialect postgresql --schema events`, the first statement is:

```
CREATE TABLE events.messages (
    global_position BIGINT GENERATED BY DEFAULT AS IDENTITY (START WITH 1),
    id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    category TEXT NOT NULL,
    position BIGINT NOT NULL,
    type TEXT NOT NULL,
    data JSONB,
    metadata JSONB,
    time TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (global_position),
    CONSTRAINT uq_messages_stream_position UNIQUE (stream_name, position),
    CONSTRAINT uq_messages_id UNIQUE (id)
);
```

**Options**

| Option      | Description                     | Default                 |
| ----------- | ------------------------------- | ----------------------- |
| `--domain`  | Domain module path              | `.` (current directory) |
| `--dialect` | `sqlite` or `postgresql`        | The store's database    |
| `--schema`  | PostgreSQL schema of the tables | The store's schema      |

The command exits 2 when the domain's event store is not the `sql` provider, and when `--schema` is given with the `sqlite` dialect, because SQLite has no schemas.

## `protean eventstore prune`

Deletes events from the [`sql` event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md) to keep its `messages` table small. The command deletes an event only when every rule below allows it:

1. The latest snapshot of the event's stream covers the event. The event's `position` is at or below the snapshot's `_version`. A stream keeps every event when it has no snapshot, when its snapshot has no integer `_version`, or when the `_version` is past the stream's newest position.
1. Every event-store subscription on the event's category, and every subscription on `$all`, has stored a read position at or past the event's `global_position`. A subscription whose position is missing or unreadable, or whose status is unknown, blocks its category. On `$all`, such a subscription blocks every category.
1. No subscription recorded the event's `global_position` as Failed or Exhausted. The dead-letter queue commands still find the event.
1. The event is not the newest event of its stream. The next write to the stream keeps its expected version.

The command reads the subscriptions the domain registers: event handlers, command handlers, projectors and process managers. Only a subscription whose type is `event_store` counts. A `stream` subscription reads a Redis stream, so it limits nothing. With `server.default_subscription_type = "stream"`, a handler counts only when its class keywords or `server.subscriptions` entry sets the `event_store` type or a profile that uses it, such as `projection`. A `position-*` stream that no registered subscription writes limits nothing either.

The command reads only the loaded domain's subscriptions. A handler in another domain or service that reads the same store, and a subscription registered after the prune, read the kept events and never see the deleted ones. They raise no error.

The command also trims the `position-*` and `recovery-checkpoint-*` streams of each registered event-store subscription. These messages are the subscription records. A subscription reads only the newest message of these streams. When the status check of a subscription raises an error, the command leaves that subscription's `position-*` stream whole and still trims its `recovery-checkpoint-*` stream. The trim deletes a subscription record when both rules below allow it:

1. The record is not its stream's newest message. After the trim the subscription restarts at the same position and rebuilds the same set of unresolved failed positions. Each stream keeps the newest message it holds when the trim deletes from it, so the last message a subscription writes during the trim stays.
1. Every subscription on `$all` has stored a read position at or past the record's `global_position`. A `$all` subscription reads these records too, and waits at each deleted position it has not read. A `$all` subscription whose position is missing or unreadable keeps every record.

The trim leaves these streams whole:

- A stream of a subscription the domain no longer registers. The command takes each stream's full name from a subscription the loaded domain registers, so an aggregate stream whose category is `position` gets only the event rules above.
- The `failed-*` streams. The dead-letter queue commands read every record in them.
- Every subscription stream on a run with `--category` or `--stream`. That run deletes events only.

Before it deletes, the command prints the events it would delete per category and the subscription records it would delete. It then asks for confirmation:

```
$ protean eventstore prune --domain=shop.py
Events to delete:
  shop::order: 33
Total: 33
Subscription records to delete: 12
Once these events are deleted, a load that needs one of them raises ObjectNotFoundError, such as an at_version or as_of before the stream's snapshot.
A $all subscription that reads from before the deleted messages waits gap_timeout_seconds at each deleted position.
Delete these events and records? [y/N]: y
Deleted events:
  shop::order: 33
Total: 33
Deleted subscription records: 12
```

The command applies the rules again when it deletes, so it also deletes the events that became eligible after it printed the counts, such as the events a new snapshot covers.

The command deletes in batches of 1000 events. Each batch commits in its own transaction. Before the first batch, it runs two queries per stream with a snapshot and holds every global position it will delete in memory.

After a prune, the store keeps the snapshot and the events after it. A load of the current state reads the snapshot and those events, so it returns the same aggregate as before. With `--stream`, the command also deletes the events after the snapshot that rules 2 to 4 allow. A later load of the current state then raises `ObjectNotFoundError` when an event it would replay was deleted. The prompt says so when `--stream` is given.

A load also replays from position 0 when the snapshot no longer constructs against the aggregate's schema. On a pruned stream that load raises `ObjectNotFoundError`, so a schema change that breaks the snapshot makes the aggregate unloadable until the snapshot constructs again.

A load that reads a snapshot while another process writes a newer snapshot and prunes the stream can find the events after the older snapshot deleted. That load raises `ObjectNotFoundError`, and a retry reads the newer snapshot.

A snapshot write without an expected version keeps a stored snapshot that already covers events when the write runs, if the written snapshot is older. The load and `create_snapshot` write snapshots that way. A snapshot write that was built before the prune therefore leaves the newer snapshot in place, and the aggregate stays loadable. The `sql` event store applies [this rule](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/#snapshots).

A load with `at_version` starts from the snapshot when the snapshot's version is at or below `at_version`, and from position 0 otherwise. It raises `ObjectNotFoundError` when an event it would replay was deleted.

A load with `as_of` finds the last kept event written by that time and loads its version as an `at_version` load does. It also raises `ObjectNotFoundError` when no kept event was written by that time, or when the event after that kept event was deleted, because the version at that time is then unknown.

A later `protean projection rebuild` replays only the events the store keeps, so the rebuilt projection holds only the state those events build. A `$all` subscription that starts after a prune, as a new handler or after a position reset, waits `gap_timeout_seconds` (5 by default) at each deleted global position and then logs "Abandoning gap" for it. A deleted event and a deleted subscription record each leave one such position. The subscription steps over one deleted position per wait, so at the default 100,000 deleted positions hold it for about 6 days.

`protean eventstore verify` reports a `position_gap` for each run of missing positions in a pruned stream and in each trimmed subscription stream, and exits 1. A stream that keeps a Failed event between deleted events gets more than one.

**Options**

| Option        | Description                                                                                      | Default                      |
| ------------- | ------------------------------------------------------------------------------------------------ | ---------------------------- |
| `--domain`    | Domain module path                                                                               | `.` (current directory)      |
| `--category`  | Prune only the streams of this category, such as `shop::order`                                   | Every category               |
| `--stream`    | Prune only this stream. Rule 1 then covers every event of the stream, with or without a snapshot | Every stream with a snapshot |
| `--dry-run`   | Print the counts and delete nothing                                                              | Off                          |
| `--yes`, `-y` | Delete without the confirmation prompt                                                           | Off                          |

The command exits 2 in these cases:

- The domain's event store is not the `sql` provider.
- `--stream` names a `position-*`, `recovery-*` or `failed-*` stream.
- `--stream` names a process manager's stream. A process manager counts the events of its stream to find the expected version of its next write, so a pruned stream would fail that write.
- `--category` holds a `-`, or `--stream` is not in `--category`.

When it cannot read a subscription's failed records, it exits 1 and deletes nothing.

## Backup and restore

`verify` checks the store's *internal* consistency. Physical backup and restore stay with the database and its own tooling. For MessageDB, that means the PostgreSQL tooling (`pg_dump`, `pg_restore`, and point-in-time recovery). Run `protean eventstore verify` after a restore to confirm the recovered store is internally consistent.

## Domain discovery

The `protean eventstore` commands use the same domain discovery mechanism as `protean server`. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.
