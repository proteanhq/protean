# Move to Another Event Store

ES

A script copies an application's events and commands from one event store to another, and points every subscription at the end of the new store. The examples move `my_app` from a `sql` store in a SQLite file to Message DB. See [Moving Between Event Stores](https://docs.proteanhq.com/dev/patterns/moving-between-event-stores/index.md) for the reasons behind the script, what it leaves behind, and when to use a database tool.

______________________________________________________________________

## Finish the pending work

Keep the server running until every subscription has processed every message and every retry has finished. Then list the messages in the dead letter queue:

```
protean eventstore dlq list --domain=my_app
```

Replay or purge each message the command lists, because the script leaves the `failed-*` streams behind. The list shows only messages with no retries left. See [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md) for the commands. A replayed message can raise new events, so let the server process those too. When a replay fails again, restart the server. A running server retries that message only after a restart.

The script refuses to move a store that still holds a failed message, with or without retries left.

## Stop every process that writes to the store

Stop the server, the API and every worker. On a clean stop, the server writes each subscription's position. Then check that every event-store subscription shows a lag of 0:

```
protean subscriptions status --domain=my_app
```

A subscription of one of these kinds can show another value when it has caught up:

- **A subscription whose stream holds no messages:** It shows `-`.
- **A subscription to `$all`:** It shows a lag above 0, because the count includes the position records that subscriptions write. The script leaves those records out, so its own check decides for this subscription.
- **A subscription to a stream category, of a handler that sets `source_stream`:** It shows a lag above 0 when the last messages in its stream came from another source. The subscription drops those messages and does not record a position past them. Name its source stream in the script, as [Check that every subscription has caught up](#check-that-every-subscription-has-caught-up) describes. A subscription to `$all` records a position past the messages it drops, so it needs no entry in the script.

When any other subscription shows a lag above 0, start the server again and let the subscription catch up.

## Point the configuration at the new store

Change `[event_store]` in `domain.toml`, and keep every process stopped:

```
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

The commands that prepare the new store read this configuration. The script names both stores itself.

## Prepare the new store

For `message_db`, [install Message DB](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/#message-db-production) in the new database.

For the `sql` store, create the tables:

```
protean db setup --domain=my_app
```

In production, print the SQL and apply it with your database tooling:

```
protean eventstore ddl --domain=my_app
```

Start from an empty store. A stream that already holds messages fails the copy with `ExpectedVersionError`.

## Add the script

Put the functions below in one module of your application. They take two domains: `source`, configured with the old store, and `target`, configured with the new store. The script copies stored messages as they are, so neither domain needs the application's elements registered.

### Read the parts of a stored message

```
from typing import Any, NamedTuple
from uuid import uuid4

from protean import Domain
from protean.utils.eventing import Message, Metadata


class StoredMessage(NamedTuple):
    """A message as an event store holds it."""

    stream: str
    type: str
    position: int
    global_position: int
    data: dict[str, Any]
    metadata: Metadata


def as_stored(message: Message) -> StoredMessage:
    """Return the parts of ``message`` that the script reads.

    Raises:
        RuntimeError: The message has no stream, no type or no position.
    """
    metadata = message.metadata
    if (
        metadata is None
        or metadata.headers.stream is None
        or metadata.headers.type is None
        or metadata.event_store is None
        or metadata.event_store.position is None
        or metadata.event_store.global_position is None
    ):
        raise RuntimeError(f"{message!r} has no stream, type or position")
    return StoredMessage(
        stream=metadata.headers.stream,
        type=metadata.headers.type,
        position=metadata.event_store.position,
        global_position=metadata.event_store.global_position,
        data=message.data,
        metadata=metadata,
    )
```

`as_stored` raises `RuntimeError` for a message with no stream, no type or no position. The other functions read each message through it.

### Check that every subscription has caught up

```
# Streams that hold a subscription's own state. The script rebuilds the
# position streams in the target and leaves the others behind.
SUBSCRIPTION_STREAM_PREFIXES = ("position-", "failed-", "recovery-")

# The registered ``meta_.source_stream`` of each handler that sets one, by
# position stream.
SOURCE_STREAMS: dict[str, str] = {}


def read_positions(source: Domain) -> dict[str, dict[str, Any]]:
    """Return the last ``Read`` message of each position stream in ``source``.

    Each value holds the message's ``data`` and ``metadata``, keyed by stream
    name.

    Raises:
        RuntimeError: A subscription reads a single stream, or its stored
            position is before the last message it has to process.
        ValueError: A value in ``SOURCE_STREAMS`` has no domain prefix.
    """
    for stream, source_stream in SOURCE_STREAMS.items():
        # No message matches a value without the prefix, so a lag would pass.
        if "::" not in source_stream:
            raise ValueError(
                f"SOURCE_STREAMS holds {source_stream!r} for {stream}, without "
                "the domain prefix. Use the handler's meta_.source_stream"
            )

    positions: dict[str, dict[str, Any]] = {}
    # The global position of the last event or command, by category and for $all.
    # The second part of the key is the source category, or None for any source.
    last_message: dict[tuple[str, str | None], int] = {}
    for message in map(as_stored, source.event_store.read_all("$all")):
        stream, metadata = message.stream, message.metadata
        if stream.startswith("position-"):
            positions[stream] = {"data": message.data, "metadata": metadata.to_dict()}
        elif not stream.startswith(SUBSCRIPTION_STREAM_PREFIXES):
            origin_stream = metadata.domain.origin_stream if metadata.domain else None
            came_from = source.event_store.category(origin_stream or "")
            for category in (source.event_store.category(stream), "$all"):
                last_message[category, None] = message.global_position
                last_message[category, came_from] = message.global_position

    for stream, last_read in positions.items():
        origin = last_read["metadata"]["domain"]["origin_stream"]
        # A single-stream subscription saves global positions but reads its
        # stream from the saved value as a stream position, so a rewritten
        # global position cannot keep its place in the target.
        if origin != "$all" and source.event_store.category(origin) != origin:
            raise RuntimeError(f"{stream} reads the single stream {origin}")
        stored = last_read["data"]["position"]
        last = last_message.get((origin, SOURCE_STREAMS.get(stream)), 0)
        if stored < last:
            raise RuntimeError(
                f"{stream} stopped at global position {stored}, before the "
                f"last message in {origin} at {last}"
            )
    return positions
```

`read_positions` keeps the last `Read` message of each `position-*` stream. It raises `RuntimeError` when a subscription's position is before the last message in the stream it reads, and the move then writes nothing.

When a handler that reads a stream category sets `source_stream`, add its position stream and its registered source stream to `SOURCE_STREAMS`. The name of a position stream is `position-`, the handler's full name, `-` and the stream category. Read the source stream from the handler's `meta_.source_stream` after `domain.init()`, because registration adds the domain's prefix. In a domain named `shop`, `source_stream="cart"` becomes `shop::cart`. `read_positions` then compares the position with the last message from that source. It raises `ValueError` for a value without a prefix.

`read_positions` also raises `RuntimeError` for a subscription to a single stream, such as `bank::account-acc-1`. That subscription saves the global position of each message it handles, but it reads its stream from that value as a stream position. No rewritten global position keeps its place in the new store.

A subscription with no `position-*` stream in the old store has no record for the script to check. In the new store it processes every copied message again.

### Check that no failed message is left

```
def check_failed_messages(source: Domain) -> None:
    """Check that every failed message has been resolved or purged.

    Raises:
        RuntimeError: The last record of a failed message is neither
            ``Resolved`` nor ``Purged``.
    """
    # The last record of a failed message holds its status.
    statuses: dict[tuple[str, int], str] = {}
    for message in map(as_stored, source.event_store.read_all("$all")):
        if message.stream.startswith("failed-"):
            statuses[message.stream, message.data["position"]] = message.type

    for (stream, position), status in statuses.items():
        if status not in ("Resolved", "Purged"):
            raise RuntimeError(
                f"{stream} holds a failed message at global position {position}"
            )
```

`check_failed_messages` reads the last record of each failed message in the `failed-*` streams. It raises `RuntimeError` unless that record is `Resolved` or `Purged`.

### Copy the events and commands

```
def copy_messages(source: Domain, target: Domain) -> None:
    """Copy every event and command from ``source`` to ``target``."""
    for message in map(as_stored, source.event_store.read_all("$all")):
        if message.stream.startswith(SUBSCRIPTION_STREAM_PREFIXES):
            continue

        metadata = message.metadata.to_dict()
        # The target assigns its own positions.
        metadata.pop("event_store", None)
        target.event_store._write_message(
            message.stream,
            message.type,
            message.data,
            metadata,
            expected_version=message.position - 1,
        )
```

`copy_messages` skips the `position-*`, `failed-*` and `recovery-*` streams. The message ids in the metadata carry over, so idempotency checks and causation chains still match.

### Move each subscription to the end

```
def move_subscriptions_to_the_end(
    target: Domain, positions: dict[str, dict[str, Any]]
) -> int:
    """Point every subscription at the last message in ``target``.

    Returns the global position the subscriptions resume after.
    """
    last = target.event_store.read_last_message("$all")
    end = as_stored(last).global_position if last else 0
    for stream, last_read in positions.items():
        metadata = last_read["metadata"]
        metadata.pop("event_store", None)
        metadata["headers"]["id"] = str(uuid4())
        metadata["headers"]["time"] = target.clock.now().isoformat()
        target.event_store._write_message(stream, "Read", {"position": end}, metadata)
    return end
```

`move_subscriptions_to_the_end` writes one `Read` message to each position stream. The message holds the global position of the last message in the new store. It reuses the metadata of the old store's last `Read` message with a new id and time.

### Combine the steps

```
def move_event_store(source: Domain, target: Domain) -> int:
    """Copy ``source`` into ``target`` and move the subscriptions to its end.

    Run it with every process that writes to ``source`` stopped.
    """
    # The writes run in the target's context, so a memory or sql target
    # stamps each row with the target's clock.
    with target.domain_context():
        positions = read_positions(source)
        check_failed_messages(source)
        copy_messages(source, target)
        return move_subscriptions_to_the_end(target, positions)
```

## Run the move

Build the two domains and pass them to `move_event_store`:

```
def move_my_app(old_store: dict[str, str], new_store: dict[str, str]) -> int:
    """Move the events between two stores, each given as an ``event_store`` table."""
    source = Domain(name="MyApp", config={"event_store": old_store})
    target = Domain(name="MyApp", config={"event_store": new_store})
    source.init(traverse=False)
    target.init(traverse=False)
    return move_event_store(source, target)


def move_sqlite_to_message_db(sqlite_uri: str, message_db_uri: str) -> int:
    return move_my_app(
        {"provider": "sql", "database_uri": sqlite_uri},
        {"provider": "message_db", "database_uri": message_db_uri},
    )
```

Call `move_sqlite_to_message_db` once, from a one-off script or a Python shell. Its first argument is the old store's URI, such as `sqlite:///myapp.db`. Its second argument is the `database_uri` from the new `[event_store]` table.

For another pair of `sql` or `message_db` stores, call `move_my_app` with their two `event_store` tables. Give each table its own `database_uri`. The two domains have no `[databases]` configuration, so a `sql` table cannot take its URI from there. A `memory` store cannot be the source, because its events exist only in the process that wrote them.

When the function returns, start the server, the API and the workers. Each subscription with a `position-*` stream in the old store processes only the messages written after the move. A subscription without one processes every copied message again.

## Clear pending work the script finds

The script checks the old store before it writes to the new one. When it raises `RuntimeError` for a lagging subscription or a failed message, clear that work in the old store:

1. Point `[event_store]` back at the old store. A server that starts with the new configuration does not read the old store's messages.
1. Start the server, and repeat [Finish the pending work](#finish-the-pending-work) and [Stop every process that writes to the store](#stop-every-process-that-writes-to-the-store).
1. Point `[event_store]` at the new store, and run the script again.

## Run the move again after a failure

When the copy itself fails, the messages copied before the failure stay in the new store. A second run stops at the first of them with `ExpectedVersionError`. Delete every row of the new store's `messages` table before the next run. Message DB keeps the table in its `message_store` schema.

## Write the snapshots

The new store holds no snapshots. The first load of an aggregate past `snapshot_threshold` writes a new snapshot. To write them all at once, run this command against the new store:

```
protean snapshot create --domain=my_app
```

See [`protean snapshot`](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md) for its options.
