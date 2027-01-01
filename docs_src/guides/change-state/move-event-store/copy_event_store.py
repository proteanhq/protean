# --8<-- [start:stored_message]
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


# --8<-- [end:stored_message]


# --8<-- [start:check]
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


# --8<-- [end:check]


# --8<-- [start:check_failures]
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


# --8<-- [end:check_failures]


# --8<-- [start:copy]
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


# --8<-- [end:copy]


# --8<-- [start:positions]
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


# --8<-- [end:positions]


# --8<-- [start:run]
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


# --8<-- [end:run]


# --8<-- [start:move_my_app]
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


# --8<-- [end:move_my_app]
