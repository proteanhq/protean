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
those too.

## Stop every process that writes to the store

Stop the server, the API and every worker. On a clean stop, the server writes
each subscription's position. Then check that every event-store subscription
shows a lag of 0:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:lag"
```

A subscription whose stream holds no messages shows `-` as its lag.

When a subscription shows a higher lag, start the server again and let the
subscription catch up.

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

### Check that every subscription has caught up

```python
--8<-- "guides/change-state/move-event-store/copy_event_store.py:check"
```

`read_positions` keeps the last `Read` message of each `position-*` stream.
It raises `RuntimeError` when a subscription's position is before the last
message in the stream it reads, and the move then writes nothing.

It also raises `RuntimeError` for a subscription to a single stream, such as
`bank::account-acc-1`. That subscription saves the global position of each
message it handles, but it reads its stream from that value as a stream
position. No rewritten global position keeps its place in the new store.

A subscription with no `position-*` stream in the old store has no record for
the script to check. In the new store it processes every copied message again.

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

### Combine the three steps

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
second argument is the `database_uri` from the new `[event_store]` table. For
another pair of stores, call `move_my_app` with their two `event_store` tables.

When the function returns, start the server, the API and the workers. Each
subscription processes only the messages written after the move.

## Run the move again after a failure

The messages copied before the failure stay in the new store, and a second run
stops at the first of them with `ExpectedVersionError`. Delete every row of
the new store's `messages` table before the next run. Message DB keeps the
table in its `message_store` schema.

## Write the snapshots

The new store holds no snapshots. The first load of an aggregate past
`snapshot_threshold` writes a new snapshot. To write them all at once, run
this command against the new store:

```bash
--8<-- "guides/change-state/move-event-store/commands.sh:snapshots"
```

See [`protean snapshot`](../../reference/cli/data/snapshot.md) for its options.
