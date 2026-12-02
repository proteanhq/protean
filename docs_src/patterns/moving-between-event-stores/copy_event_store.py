# --8<-- [start:copy]
from typing import Any
from uuid import uuid4

from protean import Domain

# Streams that hold a subscription's own state. The script rebuilds the
# position streams in the target and leaves the others behind.
SUBSCRIPTION_STREAM_PREFIXES = ("position-", "failed-", "recovery-")


def copy_messages(source: Domain, target: Domain) -> dict[str, dict[str, Any]]:
    """Copy every event and command from ``source`` to ``target``.

    Returns the metadata of the last message in each subscription position
    stream of ``source``, by stream name.
    """
    positions: dict[str, dict[str, Any]] = {}
    for message in source.event_store.read_all("$all"):
        headers = message.metadata.headers
        metadata = message.metadata.to_dict()
        # The target assigns its own positions.
        metadata.pop("event_store", None)

        if headers.stream.startswith("position-"):
            positions[headers.stream] = metadata
        if headers.stream.startswith(SUBSCRIPTION_STREAM_PREFIXES):
            continue

        target.event_store._write_message(
            headers.stream,
            headers.type,
            message.data,
            metadata,
            expected_version=message.metadata.event_store.position - 1,
        )
    return positions


# --8<-- [end:copy]


# --8<-- [start:positions]
def move_subscriptions_to_the_end(
    target: Domain, positions: dict[str, dict[str, Any]]
) -> int:
    """Point every subscription at the last message in ``target``.

    Returns the global position the subscriptions resume after.
    """
    last = target.event_store.read_last_message("$all")
    end = last.metadata.event_store.global_position if last else 0
    for stream, metadata in positions.items():
        metadata["headers"]["id"] = str(uuid4())
        metadata["headers"]["time"] = target.clock.now().isoformat()
        target.event_store._write_message(stream, "Read", {"position": end}, metadata)
    return end


# --8<-- [end:positions]


# --8<-- [start:run]
def move_event_store(source: Domain, target: Domain) -> int:
    """Copy ``source`` into ``target`` and move the subscriptions to its end.

    Run it with the server stopped and every subscription caught up.
    """
    with source.domain_context():
        positions = copy_messages(source, target)
    with target.domain_context():
        return move_subscriptions_to_the_end(target, positions)


# --8<-- [end:run]
