"""The event store's integrity check.

`verify` reads every row of a store through its `EventStorePort` members and
reports each row that breaks one of the store's internal invariants. It
changes nothing. ``protean eventstore verify`` prints its report.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from protean.port.event_store import EventStorePort, RawMessage


class ViolationKind(StrEnum):
    """The kind of an [`IntegrityViolation`][protean.infra.integrity.IntegrityViolation].

    Each value is a stable machine token in the ``protean eventstore verify
    --json`` output.
    """

    DUPLICATE_MESSAGE_ID = "duplicate_message_id"
    POSITION_GAP = "position_gap"
    NON_MONOTONIC_GLOBAL_POSITION = "non_monotonic_global_position"
    SNAPSHOT_AHEAD_OF_STREAM = "snapshot_ahead_of_stream"
    MALFORMED_MESSAGE = "malformed_message"
    MALFORMED_SNAPSHOT = "malformed_snapshot"


@dataclass(frozen=True)
class IntegrityViolation:
    """One break of an internal invariant of the event store.

    ``kind`` names the invariant that broke. ``stream`` and ``position`` name
    where the store breaks it. Either is ``None`` when the violation belongs to
    no single stream or position. ``detail`` is an explanation for a person to
    read.
    """

    kind: ViolationKind
    stream: str | None
    position: int | None
    detail: str


@dataclass(frozen=True)
class IntegrityReport:
    """The result of [`verify`][protean.infra.event_store.EventStore.verify].

    ``message_count`` counts every scanned message outside a snapshot stream.
    ``stream_count`` counts the other streams that held at least one message
    with both an ``id`` and a ``position``. ``ok`` is
    ``True`` exactly when the report holds no violations. The shape of
    ``as_dict()``, with ``ok``, is the stable contract of
    ``protean eventstore verify --json``.
    """

    message_count: int
    stream_count: int
    violations: tuple[IntegrityViolation, ...] = ()

    def __post_init__(self) -> None:
        # A tuple stops a caller from appending to the report after construction.
        # ``frozen=True`` blocks only the reassignment of attributes.
        if not isinstance(self.violations, tuple):
            object.__setattr__(self, "violations", tuple(self.violations))

    @property
    def ok(self) -> bool:
        """Whether the scan found no violations."""
        return not self.violations

    def as_dict(self) -> dict[str, Any]:
        """Return the ``data`` payload of ``--json`` output, with ``ok``."""
        # ``dataclasses.asdict`` leaves out the ``ok`` property.
        return {
            "ok": self.ok,
            "message_count": self.message_count,
            "stream_count": self.stream_count,
            "violations": [asdict(v) for v in self.violations],
        }


# ``shop::snapshot-1`` is an event stream of an aggregate named ``Snapshot``. The
# lookbehind stops the second colon of its ``::`` from starting a match.
_SNAPSHOT_MARKER = re.compile(r"(?<!:):snapshot-")

# A row from ``$all`` that lacks one of these fields is malformed. The list leaves
# out ``global_position``, because the ``$all`` read filters ``>= position`` and
# both adapters make the column NOT NULL. The read never returns a row without it.
_REQUIRED_FIELDS = ("id", "stream_name", "position")


def _iter_all_messages(
    adapter: EventStorePort, batch_size: int = 1000
) -> Iterator[RawMessage]:
    """Yield every raw row in the store in ``global_position`` order.

    The rows stay stored dicts with no deserialization, so snapshot rows and
    malformed rows reach ``verify`` intact.
    """
    position = 0
    while True:
        batch = adapter.get_all_messages(position=position, limit=batch_size)
        if not batch:
            return
        yield from batch
        if len(batch) < batch_size:
            return
        # The read includes ``position``, so the next page starts one past the last
        # ``global_position``. In a corrupt store, this read skips a row on the next
        # page that shares the last ``global_position``. The read contract gives no
        # unique cursor that would catch it.
        position = batch[-1]["global_position"] + 1


def _is_snapshot_stream(stream: str) -> bool:
    return _SNAPSHOT_MARKER.search(stream) is not None


def _check_body(
    msg: Mapping[str, Any],
    stream: str,
    position: int,
    snapshot_version: dict[str, int],
) -> IntegrityViolation | None:
    """Check one well-formed row's ``data`` and return its violation, if any.

    A snapshot row with a valid ``_version`` records it in
    ``snapshot_version`` for the head check.
    """
    if _is_snapshot_stream(stream):
        return _check_snapshot_body(msg, stream, position, snapshot_version)
    data = msg.get("data")
    # An empty dict is a valid body. Message DB's ``data`` column is
    # ``jsonb``, so it can also hold an array, string or number, which no
    # reader can turn into a message.
    if isinstance(data, dict):
        return None
    detail = (
        "Message data is NULL."
        if data is None
        else f"Message data is a {type(data).__name__}, not an object."
    )
    return IntegrityViolation(
        kind=ViolationKind.MALFORMED_MESSAGE,
        stream=stream,
        position=position,
        detail=detail,
    )


def _check_snapshot_body(
    msg: Mapping[str, Any],
    stream: str,
    position: int,
    snapshot_version: dict[str, int],
) -> IntegrityViolation | None:
    """Record a snapshot row's ``_version``, or return its violation."""
    data = msg.get("data")
    # This check reports a snapshot whose data is not a dict, or whose ``_version``
    # is missing or not a plain int. Dropping it from the head check would hide
    # the corruption. ``bool`` subclasses ``int``, so the check excludes it.
    version = data.get("_version") if isinstance(data, dict) else None
    if isinstance(version, int) and not isinstance(version, bool):
        snapshot_version[stream] = version
        return None
    return IntegrityViolation(
        kind=ViolationKind.MALFORMED_SNAPSHOT,
        stream=stream,
        position=position,
        detail="Snapshot data is not a dict or its _version is not an integer.",
    )


def verify(adapter: EventStorePort) -> IntegrityReport:
    """Check the store's internal invariants and report every violation.

    Reads the whole store through ``$all``. Then reads each snapshot stream
    that ``snapshot_streams()`` lists and ``$all`` left out. Changes nothing.
    Checks that:

    - every row carries ``id``, ``stream_name`` and ``position``,
    - each stream's ``position`` runs from 0 with no gaps,
    - ``global_position`` strictly increases across the store,
    - message ids are unique,
    - every row outside a snapshot stream has a body that is an
      object (``data`` is a dict, not NULL, an array or a scalar),
    - each snapshot stream holds a well-formed snapshot whose
      ``_version`` is not past the head of its aggregate stream.

    A corrupt row, such as one missing a required field, a message with a
    NULL or non-object body or a snapshot with a non-integer ``_version``,
    is reported as a violation and never skipped. A NULL or non-object body
    is reported as ``malformed_message`` and still counts as its stream's
    position. A row the adapter cannot decode, such as invalid JSON in a
    SQLite column, makes the adapter's read raise, and ``verify`` raises.

    A snapshot stream has a name such as ``shop::order:snapshot-1``. When
    ``$all`` returns ``shop::snapshot-1``, a stream of an aggregate named
    ``Snapshot``, ``verify`` checks and counts it as an event stream.
    ``message_count`` and ``stream_count`` leave out snapshot streams on every
    adapter.

    Events a Unit of Work holds until commit are not in the store, so a
    snapshot written in the same Unit of Work can read as ahead of its stream.
    """
    violations: list[IntegrityViolation] = []

    seen_ids: set[str] = set()
    prev_global_position: int | None = None
    # Per stream: the last position seen and the highest position. Within the
    # ``global_position`` scan, a stream's rows arrive in position order.
    last_position: dict[str, int] = {}
    stream_head: dict[str, int] = {}
    # Per snapshot stream: the ``_version`` of its most recent snapshot.
    snapshot_version: dict[str, int] = {}
    # Every stream the scan returned, including one with only malformed rows,
    # which never reaches ``stream_head``.
    scanned_streams: set[str] = set()

    message_count = 0
    # Scan raw rows: ``read_all`` leaves out snapshot rows and raises on
    # malformed rows, and this check must inspect both.
    for msg in _iter_all_messages(adapter):
        stream = msg.get("stream_name")
        position = msg.get("position")
        global_position = msg.get("global_position")
        message_id = msg.get("id")

        # The order check runs before the malformed-row guard can ``continue``. A
        # malformed row can also break the order, and ``verify`` reports every
        # violation. Every row from ``$all`` carries a ``global_position``,
        # because the read filters ``>= position``.
        assert global_position is not None  # read-contract guarantee (mypy)
        violation = _global_order_violation(
            stream, position, global_position, prev_global_position
        )
        if violation is not None:
            violations.append(violation)
        prev_global_position = global_position
        if stream is not None:
            scanned_streams.add(stream)
        if stream is None or not _is_snapshot_stream(stream):
            message_count += 1

        # The remaining checks need the required fields. On a row without them,
        # the checks would crash or report a false gap.
        violation = _missing_fields_violation(msg, stream, position)
        if violation is not None:
            violations.append(violation)
            continue

        # The guard above leaves only rows with the required fields. The assert
        # narrows their raw ``Any | None`` values for mypy.
        assert message_id is not None and stream is not None and position is not None

        violations.extend(
            _identity_and_position_violations(
                message_id,
                stream,
                position,
                seen_ids,
                last_position,
                stream_head,
            )
        )

        violation = _check_body(msg, stream, position, snapshot_version)
        if violation is not None:
            violations.append(violation)

    violations.extend(
        _unscanned_snapshot_violations(
            adapter, scanned_streams, snapshot_version, seen_ids
        )
    )
    violations.extend(_snapshot_violations(adapter, snapshot_version, stream_head))

    return IntegrityReport(
        message_count=message_count,
        stream_count=sum(not _is_snapshot_stream(stream) for stream in stream_head),
        violations=tuple(violations),
    )


def _global_order_violation(
    stream: Any,
    position: Any,
    global_position: int,
    prev_global_position: int | None,
) -> IntegrityViolation | None:
    if prev_global_position is not None and global_position <= prev_global_position:
        return IntegrityViolation(
            kind=ViolationKind.NON_MONOTONIC_GLOBAL_POSITION,
            stream=stream,
            position=position,
            detail=(
                f"global_position {global_position} does not exceed "
                f"the previous {prev_global_position}."
            ),
        )
    return None


def _missing_fields_violation(
    msg: Mapping[str, Any], stream: Any, position: Any
) -> IntegrityViolation | None:
    """Return a violation when ``msg`` lacks a required field."""
    # The check covers absence only, because every adapter types these columns.
    # The list leaves out ``data``, because Message DB allows a NULL body. Such a
    # row still holds its position, and ``verify`` checks the body later.
    missing = [f for f in _REQUIRED_FIELDS if msg.get(f) is None]
    if not missing:
        return None
    return IntegrityViolation(
        kind=ViolationKind.MALFORMED_MESSAGE,
        stream=stream,
        position=position,
        detail=f"Message is missing required field(s): {', '.join(missing)}.",
    )


def _identity_and_position_violations(
    message_id: str,
    stream: str,
    position: int,
    seen_ids: set[str],
    last_position: dict[str, int],
    stream_head: dict[str, int],
) -> list[IntegrityViolation]:
    """Check a row's message ID and stream position, and record both.

    Returns a duplicate-ID violation before a position-gap violation.
    """
    violations: list[IntegrityViolation] = []

    violation = _duplicate_id_violation(message_id, stream, position, seen_ids)
    if violation is not None:
        violations.append(violation)

    expected = last_position.get(stream, -1) + 1
    if position != expected:
        violations.append(
            IntegrityViolation(
                kind=ViolationKind.POSITION_GAP,
                stream=stream,
                position=position,
                detail=(
                    f"Stream '{stream}' jumps to position {position}; "
                    f"expected {expected}."
                ),
            )
        )
    last_position[stream] = position
    stream_head[stream] = max(stream_head.get(stream, -1), position)

    return violations


def _duplicate_id_violation(
    message_id: str, stream: str, position: int, seen_ids: set[str]
) -> IntegrityViolation | None:
    """Return a violation when ``message_id`` is in ``seen_ids``, and record it."""
    duplicate = message_id in seen_ids
    seen_ids.add(message_id)
    if not duplicate:
        return None
    return IntegrityViolation(
        kind=ViolationKind.DUPLICATE_MESSAGE_ID,
        stream=stream,
        position=position,
        detail=f"Message id '{message_id}' appears more than once.",
    )


def _unscanned_snapshot_violations(
    adapter: EventStorePort,
    scanned_streams: set[str],
    snapshot_version: dict[str, int],
    seen_ids: set[str],
) -> list[IntegrityViolation]:
    """Check each snapshot stream the store lists that the scan did not return.

    A store that keeps snapshots apart from its events, such as the sql event
    store, leaves them out of ``$all``. Records a well-formed snapshot in
    ``snapshot_version`` for the head check.
    """
    violations: list[IntegrityViolation] = []
    for snapshot_stream in adapter.snapshot_streams():
        # The scan already checked a stream it returned. Reading it again
        # would report it twice. An adapter can also list an event stream here,
        # such as ``shop::snapshot-1``, because its name holds ``:snapshot-``.
        if snapshot_stream in scanned_streams:
            continue
        row = adapter.get_last_stream_message(snapshot_stream)
        # A ``clear()`` between the listing and this read leaves no row to check.
        if row is None:
            continue
        violation = _missing_fields_violation(row, snapshot_stream, row.get("position"))
        if violation is not None:
            violations.append(violation)
            continue
        violation = _duplicate_id_violation(
            row["id"], snapshot_stream, row["position"], seen_ids
        )
        if violation is not None:
            violations.append(violation)
        # The store keeps this row as a snapshot, but its name gives no separate
        # aggregate stream. The head check would compare the row with itself.
        if not _is_snapshot_stream(snapshot_stream):
            violations.append(
                IntegrityViolation(
                    kind=ViolationKind.MALFORMED_SNAPSHOT,
                    stream=snapshot_stream,
                    position=row["position"],
                    detail=(
                        f"Snapshot stream name '{snapshot_stream}' does not "
                        "identify an aggregate stream."
                    ),
                )
            )
            continue
        violation = _check_snapshot_body(
            row, snapshot_stream, row["position"], snapshot_version
        )
        if violation is not None:
            violations.append(violation)
    return violations


def _snapshot_violations(
    adapter: EventStorePort,
    snapshot_version: dict[str, int],
    stream_head: dict[str, int],
) -> list[IntegrityViolation]:
    """Return a violation per snapshot whose ``_version`` is past its stream head."""
    violations: list[IntegrityViolation] = []
    for snap_stream, version in snapshot_version.items():
        aggregate_stream = _SNAPSHOT_MARKER.sub("-", snap_stream, count=1)
        head = stream_head.get(aggregate_stream)
        if head is None:
            # A write during the scan can add the aggregate stream after the
            # scan passed it, so read its head before calling it absent.
            last = adapter.get_last_stream_message(aggregate_stream)
            position = last.get("position") if last is not None else None
            head = position if isinstance(position, int) else -1
        if version > head:
            violations.append(
                IntegrityViolation(
                    kind=ViolationKind.SNAPSHOT_AHEAD_OF_STREAM,
                    stream=snap_stream,
                    position=None,
                    detail=(
                        f"Snapshot _version {version} exceeds the head position "
                        f"{head} of aggregate stream '{aggregate_stream}'."
                    ),
                )
            )
    return violations
