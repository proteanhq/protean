"""Delete the events of a SQL event store that snapshots cover and every subscription read.

Also deletes the older messages of a subscription's position and recovery-checkpoint
streams, and keeps any message a ``$all`` subscription has not read.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator, Mapping
from typing import TYPE_CHECKING

from sqlalchemy import Connection, func, select

from protean.adapters.event_store.sql.store import _SNAPSHOT_MARKER, _category

if TYPE_CHECKING:
    from protean.adapters.event_store.sql.store import SqlEventStore

# The rows one delete statement removes, each batch in its own transaction.
BATCH_SIZE = 1000

# The ``read_positions`` key of a subscription that reads every category.
ALL_CATEGORIES = "$all"


def prune_events(
    store: SqlEventStore,
    *,
    read_positions: Mapping[str, int],
    failed_positions: frozenset[int],
    category: str | None,
    stream: str | None,
    dry_run: bool,
) -> dict[str, int]:
    """Delete the events that snapshots cover and every subscription read, and count them.

    An event is deleted when every rule below allows it:

    1. Its stream's latest snapshot covers it: its ``position`` is at or below
       the snapshot's ``_version``. A stream without a snapshot keeps every
       event. With ``stream``, prune considers only that stream, and every
       event of it is covered.
    2. Every subscription on its category, and on ``$all``, has read it.
       ``read_positions`` maps a category, or ``$all``, to the lowest global
       position its subscriptions stored. An event is read when its
       ``global_position`` is at or below that position. A category with
       neither key in ``read_positions`` has no limit.
    3. Its ``global_position`` is not in ``failed_positions``.
    4. It is not its stream's newest event.

    ``category`` limits prune to the streams of that category. Each batch of
    ``BATCH_SIZE`` deletes commits in its own transaction, outside any Unit of
    Work.

    Returns:
        The number of events deleted per category, or with ``dry_run`` the
        number a real run would delete. A category with none is left out.
    """
    with store._engine.connect() as conn:
        covered = _covered_versions(conn, store, stream)
        candidates = sorted(
            _candidates(
                conn, store, covered, read_positions, failed_positions, category
            )
        )

    if not dry_run:
        _delete(store, [global_position for global_position, _ in candidates])
    return dict(Counter(event_category for _, event_category in candidates))


def _covered_versions(
    conn: Connection, store: SqlEventStore, stream: str | None
) -> dict[str, int | None]:
    """Map each event stream that rule 1 covers to the last position it covers.

    ``None`` covers every position: the stream the operator named.
    """
    if stream is not None:
        return {stream: None}
    _, snapshots = store._tables()
    statement = select(snapshots.c.stream_name, snapshots.c.data["_version"])
    if conn.dialect.name == "sqlite":
        # SQLite's JSON_EXTRACT returns 1 for ``true``, so the type check below
        # cannot tell a boolean ``_version`` from an integer one.
        statement = statement.where(
            func.json_type(snapshots.c.data, "$._version") == "integer"
        )
    rows = conn.execute(statement)
    covered: dict[str, int | None] = {}
    for snapshot_stream, version in rows:
        # A snapshot without an integer ``_version`` covers nothing.
        if type(version) is int:
            covered[snapshot_stream.replace(_SNAPSHOT_MARKER, "-", 1)] = version
    return covered


def _candidates(
    conn: Connection,
    store: SqlEventStore,
    covered: Mapping[str, int | None],
    read_positions: Mapping[str, int],
    failed_positions: frozenset[int],
    category: str | None,
) -> Iterator[tuple[int, str]]:
    """Yield the ``(global_position, category)`` of each event prune deletes."""
    messages, _ = store._tables()
    for event_stream, version in covered.items():
        event_category = _category(event_stream)
        if category is not None and event_category != category:
            continue
        last = _last_position(conn, store, event_stream, version)
        if last is None:
            continue
        statement = select(messages.c.global_position).where(
            messages.c.stream_name == event_stream, messages.c.position <= last
        )
        read_limit = _read_limit(read_positions, event_category)
        if read_limit is not None:
            statement = statement.where(messages.c.global_position <= read_limit)
        for global_position in conn.execute(statement).scalars():
            if global_position not in failed_positions:
                yield int(global_position), event_category


def _last_position(
    conn: Connection, store: SqlEventStore, event_stream: str, version: int | None
) -> int | None:
    """Return the last position of ``event_stream`` that rules 1 and 4 allow.

    ``None`` when the stream has no events, or ``version`` is past its newest
    position.
    """
    messages, _ = store._tables()
    newest: int | None = conn.execute(
        select(func.max(messages.c.position)).where(
            messages.c.stream_name == event_stream
        )
    ).scalar_one()
    if newest is None or (version is not None and version > newest):
        # A snapshot ahead of its stream does not match the events it claims
        # to cover, so it covers none of them.
        return None
    return newest - 1 if version is None else min(version, newest - 1)


def _read_limit(read_positions: Mapping[str, int], category: str) -> int | None:
    """Return the highest global position every subscription on ``category`` read.

    ``None`` when no subscription reads ``category``.
    """
    limits = [
        read_positions[key]
        for key in (category, ALL_CATEGORIES)
        if key in read_positions
    ]
    return min(limits) if limits else None


def _delete(store: SqlEventStore, global_positions: list[int]) -> None:
    """Delete the events at ``global_positions``, ``BATCH_SIZE`` per transaction."""
    messages, _ = store._tables()
    for start in range(0, len(global_positions), BATCH_SIZE):
        batch = global_positions[start : start + BATCH_SIZE]
        # The store's write engine starts each SQLite transaction with BEGIN
        # IMMEDIATE, so a batch waits for a writer instead of failing midway.
        with store._write_engine.begin() as conn:
            conn.execute(messages.delete().where(messages.c.global_position.in_(batch)))


def trim_streams(
    store: SqlEventStore,
    *,
    streams: Collection[str],
    dry_run: bool,
    read_limit: int | None = None,
) -> int:
    """Delete every message of each of ``streams`` except its newest, and count them.

    The newest message is the one with the stream's highest ``position`` when
    that stream's delete runs, so the last message written to a stream during
    the trim stays. With ``read_limit``, a
    message whose ``global_position`` is above it also stays. Each stream's
    delete commits in its own transaction, outside any Unit of Work.

    Returns:
        The number of messages deleted, or with ``dry_run`` the number a real
        run would delete.
    """
    messages, _ = store._tables()
    total = 0
    for stream_name in sorted(set(streams)):
        newest = (
            select(func.max(messages.c.position))
            .where(messages.c.stream_name == stream_name)
            .scalar_subquery()
        )
        older = (messages.c.stream_name == stream_name) & (messages.c.position < newest)
        if read_limit is not None:
            older &= messages.c.global_position <= read_limit
        if dry_run:
            with store._engine.connect() as conn:
                total += conn.execute(
                    select(func.count()).select_from(messages).where(older)
                ).scalar_one()
            continue
        # The delete reads the newest position in the same statement, so the
        # message it keeps is the newest one when the delete runs.
        with store._write_engine.begin() as conn:
            total += conn.execute(messages.delete().where(older)).rowcount
    return total
