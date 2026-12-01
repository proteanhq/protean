"""Delete the events of a SQL event store that no snapshot load or subscription needs."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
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
    """Delete the events no snapshot load or subscription needs, and count them.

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
    """Map each event stream rule 1 opens to the last position it covers.

    ``None`` covers every position: the stream the operator named.
    """
    if stream is not None:
        return {stream: None}
    _, snapshots = store._tables()
    rows = conn.execute(select(snapshots.c.stream_name, snapshots.c.data["_version"]))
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
        newest = conn.execute(
            select(func.max(messages.c.position)).where(
                messages.c.stream_name == event_stream
            )
        ).scalar_one()
        if newest is None:
            continue
        last = newest - 1 if version is None else min(version, newest - 1)
        statement = select(messages.c.global_position).where(
            messages.c.stream_name == event_stream, messages.c.position <= last
        )
        read_limit = _read_limit(read_positions, event_category)
        if read_limit is not None:
            statement = statement.where(messages.c.global_position <= read_limit)
        for global_position in conn.execute(statement).scalars():
            if global_position not in failed_positions:
                yield int(global_position), event_category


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
