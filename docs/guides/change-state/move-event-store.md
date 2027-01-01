# Move to Another Event Store

<span class="pathway-tag pathway-tag-es">ES</span>

A script copies an application's events and commands from one event store to
another, and points every subscription at the end of the new store. The examples
move `my_app` from a `sql` store in a SQLite file to Message DB. See
[Moving Between Event Stores](../../patterns/moving-between-event-stores.md)
for the reasons behind the script, what it leaves behind, and when to use a
database tool.

---

## Finish the pending work

Keep the server running until every subscription has processed every message and
every retry has finished. Then list the messages in the dead letter queue:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:dead_letters"
```

Replay or purge each message the command lists, because the script leaves the
`failed-*` streams behind. The list shows only messages with no retries left.
See [`protean eventstore dlq`](../../reference/cli/data/eventstore-dlq.md) for
the commands. A replayed message can raise new events, so let the server process
those too. When a replay fails again, restart the server. A running server
retries that message only after a restart.

The script refuses to move a store that still holds a failed message, with or
without retries left.

## Stop every process that writes to the store

Stop the server, the API and every worker. On a clean stop, the server writes
each subscription's position. Then check that every event-store subscription
shows a lag of 0:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:lag"
```

A subscription of one of these kinds can show another value when it has caught
up:

- **A subscription whose stream holds no messages:** It shows `-`.
- **A subscription to `$all`:** It shows a lag above 0, because the count
  includes the position records that subscriptions write. The script leaves
  those records out, so its own check decides for this subscription.
- **A subscription to a stream category, of a handler that sets
  `source_stream`:** It shows a lag above 0 when the last messages in its
  stream came from another source. The subscription drops those messages and
  does not record a position past them.
  Name its source stream in the script, as
  [Check that every subscription has caught up](#check-that-every-subscription-has-caught-up)
  describes. A subscription to `$all` records a position past the messages it
  drops, so it needs no entry in the script.

When any other subscription shows a lag above 0, start the server again and let
the subscription catch up.

## Point the configuration at the new store

Change `[event_store]` in `domain.toml`, and keep every process stopped:

```toml
--8<-- "guides/change-state/move-event-store/new_store.toml"
```

The commands that prepare the new store read this configuration. The script
names both stores itself.

## Prepare the new store

For `message_db`, [install Message DB](event-store-setup.md#message-db-production)
in the new database.

For the `sql` store, create the tables:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:tables"
```

In production, print the SQL and apply it with your database tooling:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:ddl"
```

Start from an empty store. A stream that already holds messages fails the copy
with `ExpectedVersionError`.

## Add the script

Put the functions below in one module of your application. They take two domains:
`source`, configured with the old store, and `target`, configured with the new
store. The script copies stored messages as they are, so neither domain needs
the application's elements registered.

### Read the parts of a stored message

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:stored_message"
```

`as_stored` raises `RuntimeError` for a message with no stream, no type or no
position. The other functions read each message through it.

### Check that every subscription has caught up

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:check"
```

`read_positions` keeps the last `Read` message of each `position-*` stream.
It raises `RuntimeError` when a subscription's position is before the last
message in the stream it reads, and the move then writes nothing.

When a handler that reads a stream category sets `source_stream`, add its
position stream and its registered source stream to `SOURCE_STREAMS`. The name of a position stream is `position-`,
the handler's full name, `-` and the stream category. Read the source stream
from the handler's `meta_.source_stream` after `domain.init()`, because
registration adds the domain's prefix. In a domain named `shop`,
`source_stream="cart"` becomes `shop::cart`. `read_positions` then compares the
position with the last message from that source. It raises `ValueError` for a
value without a prefix.

`read_positions` also raises `RuntimeError` for a subscription to a single stream, such as
`bank::account-acc-1`. That subscription saves the global position of each
message it handles, but it reads its stream from that value as a stream
position. No rewritten global position keeps its place in the new store.

A subscription with no `position-*` stream in the old store has no record for
the script to check. In the new store it processes every copied message again.

### Check that no failed message is left

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:check_failures"
```

`check_failed_messages` reads the last record of each failed message in the
`failed-*` streams. It raises `RuntimeError` unless that record is `Resolved` or
`Purged`.

### Copy the events and commands

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:copy"
```

`copy_messages` skips the `position-*`, `failed-*` and `recovery-*` streams.
The message ids in the metadata carry over, so idempotency checks and
causation chains still match.

### Move each subscription to the end

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:positions"
```

`move_subscriptions_to_the_end` writes one `Read` message to each position
stream. The message holds the global position of the last message in the new
store. It reuses the metadata of the old store's last `Read` message with a
new id and time.

### Combine the steps

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:run"
```

## Run the move

Build the two domains and pass them to `move_event_store`:

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:move_my_app"
```

Call `move_sqlite_to_message_db` once, from a one-off script or a Python shell.
Its first argument is the old store's URI, such as `sqlite:///myapp.db`. Its
second argument is the `database_uri` from the new `[event_store]` table.

For another pair of `sql` or `message_db` stores, call `move_my_app` with their
two `event_store` tables. Give each table its own `database_uri`. The two
domains have no `[databases]` configuration, so a `sql` table cannot take its
URI from there. A `memory` store cannot be the source, because its events exist
only in the process that wrote them.

When the function returns, start the server, the API and the workers. Each
subscription with a `position-*` stream in the old store processes only the
messages written after the move. A subscription without one processes every
copied message again.

## Clear pending work the script finds

The script checks the old store before it writes to the new one. When it raises
`RuntimeError` for a lagging subscription or a failed message, clear that work
in the old store:

1. Point `[event_store]` back at the old store. A server that starts with the
   new configuration does not read the old store's messages.
2. Start the server, and repeat
   [Finish the pending work](#finish-the-pending-work) and
   [Stop every process that writes to the store](#stop-every-process-that-writes-to-the-store).
3. Point `[event_store]` at the new store, and run the script again.

## Run the move again after a failure

When the copy itself fails, the messages copied before the failure stay in the
new store. A second run stops at the first of them with `ExpectedVersionError`.
Delete every row of the new store's `messages` table before the next run.
Message DB keeps the table in its `message_store` schema.

## Write the snapshots

The new store holds no snapshots. The first load of an aggregate past
`snapshot_threshold` writes a new snapshot. To write them all at once, run
this command against the new store:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:snapshots"
```

See [`protean snapshot`](../../reference/cli/data/snapshot.md) for its options.
