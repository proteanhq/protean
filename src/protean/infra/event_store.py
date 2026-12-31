"""The `EventStore` service, which builds features on the event-store adapter."""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from protean.core._replay import rebuild_values, unstored_factory_fields
from protean.core.entity import unset_time_roles
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields.resolved import identity_value
from protean.infra import causation, integrity
from protean.infra.registry import event_stores as event_store_registry
from protean.integrations.logging import SNAPSHOT_EVENT_DISCARDED, log_snapshot_event
from protean.ir.diagnostics import DiagnosticCode
from protean.port.event_store import (
    SNAPSHOT_TYPE,
    EventStoreCapabilities,
    EventStoreHealth,
    EventStorePort,
    RawMessage,
)
from protean.utils.eventing import Message
from protean.utils.from_dict import build_from_dict
from protean.utils.reflection import id_field
from protean.utils.telemetry import set_span_error

if TYPE_CHECKING:
    from protean.core.aggregate import BaseAggregate
    from protean.core.command import BaseCommand
    from protean.core.event import BaseEvent
    from protean.domain import Domain
    from protean.infra.causation import CausationNode
    from protean.infra.integrity import IntegrityReport

logger = logging.getLogger(__name__)

# Equal to the default read page size, so ``_last_non_snapshot_message`` skips
# a single trailing snapshot in one read.
_SNAPSHOT_TAIL_WINDOW = 1000


def _is_snapshot_row(raw_message: Mapping[str, Any]) -> bool:
    """Return whether ``raw_message`` is a snapshot row.

    ``Message.deserialize`` raises on a row with missing or ``None`` metadata and
    another ``type``. A corrupt row then fails the read and is never skipped.
    """
    return raw_message.get("type") == SNAPSHOT_TYPE


def _next_cursor(raw_message: Mapping[str, Any], by_global_position: bool) -> int:
    """Return the ``position`` that resumes a paged read after ``raw_message``.

    A read at ``position`` returns the row at ``position`` too. The next read
    starts at the last row's position plus one. The position comes from the
    row's top level, because ``Message.deserialize`` raises on a snapshot's
    ``None`` metadata.

    Raises:
        IncorrectUsageError: The row has no position. A persisted row always has
            one, so this row is corrupt. Paging on without a position would loop
            or end the read early.
    """
    key = "global_position" if by_global_position else "position"
    last: int | None = raw_message.get(key)
    if last is None:
        raise IncorrectUsageError(
            "Cannot page the event store: a message is missing its position."
        )
    return last + 1


def _parse_event_time(raw_time: Any) -> datetime | None:
    """Return a raw ``time`` value as a ``datetime``, or ``None`` for any other type.

    A ``RawMessage`` row holds a ``datetime``. A serialized message or header
    holds an ISO-8601 string.
    """
    if raw_time is None:
        return None
    if isinstance(raw_time, datetime):
        return raw_time
    if isinstance(raw_time, str):
        return datetime.fromisoformat(raw_time)
    return None


def _make_comparable(
    event_time: datetime, cutoff: datetime
) -> tuple[datetime, datetime]:
    """Return both datetimes without ``tzinfo`` when only one of them has it.

    MessageDB returns naive timestamps stored as UTC. The memory adapter stores
    aware ``datetime.now(UTC)`` values. Every event store timestamp is UTC, so
    the two naive values compare correctly.
    """
    event_aware = event_time.tzinfo is not None
    cutoff_aware = cutoff.tzinfo is not None

    if event_aware == cutoff_aware:
        return event_time, cutoff

    return event_time.replace(tzinfo=None), cutoff.replace(tzinfo=None)


def _is_fact_stream_identifier(identifier: str) -> bool:
    """Return whether a parsed identifier names a ``{category}-fact-{id}`` stream."""
    return identifier.startswith("fact-")


def _log_snapshot_discarded(
    part_of: type[BaseAggregate], identifier: str, error: ValidationError
) -> None:
    """Log a warning that a stored snapshot no longer fits the aggregate's schema.

    The load then replays every event of the aggregate. ``protean snapshot
    create`` rebuilds the snapshot of an aggregate that passes its checks. On a
    pruned stream the load raises
    ``ObjectNotFoundError`` and ``protean snapshot create`` keeps the snapshot.
    """
    log_snapshot_event(
        SNAPSHOT_EVENT_DISCARDED,
        aggregate=part_of.__name__,
        aggregate_id=identifier,
        reason=str(error),
    )


def _log_failed_check(
    part_of: type[BaseAggregate], identifier: str, error: Exception
) -> None:
    """Log a warning that a bulk snapshot run skips an aggregate that fails its checks.

    An error other than ``ValidationError`` adds its type and traceback.
    """
    refused = isinstance(error, ValidationError)
    logger.warning(
        "Snapshot not rebuilt: `%s` object with identifier %s fails its checks: %s",
        part_of.__name__,
        identifier,
        error if refused else f"{type(error).__name__}: {error}",
        exc_info=None if refused else error,
    )


def _rebuild_snapshot(
    part_of: type[BaseAggregate], data: Mapping[str, Any]
) -> BaseAggregate:
    """Build the aggregate a stored snapshot holds.

    Raises:
        ValidationError: The data no longer validates, or it holds no value
            for ``_version`` or for a time field of the aggregate or of a child
            entity, or it lacks the key of a field, also in a child entity or a
            value object, whose factory can give a different value on each load.
    """
    # The check runs first, because an invariant that reads a missing time
    # during construction raises ``IncorrectUsageError``.
    unset = unset_time_roles(part_of, data)
    if data.get("_version") is None:
        # A load would apply every event again on top of the snapshot's state.
        unset.append("_version")
    unset.extend(
        name for name in unstored_factory_fields(part_of, data) if name not in unset
    )
    if unset:
        raise ValidationError(
            {name: ["has no value in the snapshot"] for name in unset}
        )
    return build_from_dict(part_of, dict(data), rebuild=True)


def _apply_after_snapshot(
    aggregate: BaseAggregate, event_stream: deque[RawMessage]
) -> None:
    """Apply the events of ``event_stream`` to ``aggregate`` with invariant checks off, then check the final state as ``from_events`` does.

    An empty ``event_stream`` runs no check. The aggregate then has only the
    checks that rebuild mode ran on the snapshot. The invariant checks get their
    previous setting back afterwards.

    Raises:
        ValidationError: The state after the last event fails a field check or a
            ``post`` invariant.
    """
    if not event_stream:
        return
    previous = aggregate._disable_invariant_checks
    aggregate._disable_invariant_checks = True
    try:
        for event_message in event_stream:
            aggregate._apply(Message.deserialize(event_message).to_domain_object())
        aggregate._check_replayed_state()
    finally:
        aggregate._disable_invariant_checks = previous


def _aggregate_from_snapshot(
    service: EventStore,
    part_of: type[BaseAggregate],
    identifier: str,
    stream: str,
    at_version: int,
) -> BaseAggregate | None:
    """Build the aggregate at ``at_version`` from its latest snapshot and later events.

    Returns ``None`` when there is no snapshot, the snapshot is past
    ``at_version``, or the snapshot no longer constructs.
    """
    snapshot_message = service._require_adapter().get_last_stream_message(
        f"{part_of.meta_.stream_category}:snapshot-{identifier}"
    )
    if not snapshot_message:
        return None

    snapshot_data = snapshot_message["data"] or {}
    snapshot_version = snapshot_data.get("_version")
    # The build below refuses a version that is not a plain ``int``. A ``bool``
    # passes ``isinstance(..., int)``.
    if type(snapshot_version) is int and snapshot_version > at_version:
        return None

    try:
        aggregate = _rebuild_snapshot(part_of, snapshot_data)
    except ValidationError as exc:
        _log_snapshot_discarded(part_of, identifier, exc)
        return None

    remaining = at_version - aggregate._version
    if remaining > 0:
        event_stream = service._read_stream_fully(
            stream,
            start_position=aggregate._version + 1,
            max_rows=remaining,
        )
        _check_not_pruned(part_of, stream, event_stream, aggregate._version + 1)
        _apply_after_snapshot(aggregate, event_stream)
    return aggregate


def _aggregate_from_events(
    service: EventStore,
    part_of: type[BaseAggregate],
    stream: str,
    at_version: int,
) -> BaseAggregate | None:
    """Replay the first ``at_version + 1`` events of ``stream`` into an aggregate.

    Returns ``None`` when the stream is empty.
    """
    event_stream = service._read_stream_fully(stream, max_rows=at_version + 1)

    if not event_stream:
        return None

    _check_not_pruned(part_of, stream, event_stream)
    events = [Message.deserialize(msg).to_domain_object() for msg in event_stream]
    return part_of.from_events(events)


def _first_missing_position(
    event_stream: deque[RawMessage], start_position: int = 0
) -> int | None:
    """Return the first position missing from ``event_stream``, read from ``start_position``.

    Returns ``None`` when the rows run on from ``start_position`` without a gap.
    """
    for expected, row in enumerate(event_stream, start=start_position):
        if row["position"] != expected:
            return expected
    return None


def _check_not_pruned(
    part_of: type[BaseAggregate],
    stream: str,
    event_stream: deque[RawMessage],
    start_position: int = 0,
) -> None:
    """Raise when ``event_stream``, read from ``start_position``, has a gap.

    ``protean eventstore prune`` deletes the events a snapshot covers, and
    with ``--stream`` the events after the snapshot too. It keeps an event at
    a Failed position, so a gap can follow a kept row. A replay of the rows
    left would rebuild the wrong state.

    Raises:
        ObjectNotFoundError: A position from ``start_position`` to the last
            row read is missing.
    """
    missing = _first_missing_position(event_stream, start_position)
    if missing is not None:
        raise ObjectNotFoundError(
            f"`{part_of.__name__}` stream {stream} has no event at position "
            f"{missing}, so the aggregate cannot be rebuilt from its events. "
            "`protean eventstore prune` deletes events this way."
        )


def _written_by(event_stream: deque[RawMessage], as_of: datetime) -> list[RawMessage]:
    """Return the rows of ``event_stream`` written at or before ``as_of``."""
    written = []
    for msg in event_stream:
        event_time = _parse_event_time(msg.get("time"))
        if event_time is not None:
            et, co = _make_comparable(event_time, as_of)
            if et <= co:
                written.append(msg)
    return written


def _check_written_in_order(
    part_of: type[BaseAggregate],
    identifier: str,
    event_stream: deque[RawMessage],
    written: list[RawMessage],
    as_of: datetime,
) -> None:
    """Raise when a kept row before the last one in ``written`` is not in ``written``.

    A load at the last written row's version replays every row before it, so
    a row stamped after ``as_of`` would change the state at ``as_of``.

    Raises:
        ObjectNotFoundError: A row of ``event_stream`` before the last row of
            ``written`` was written after ``as_of``.
    """
    last_position = written[-1]["position"]
    written_positions = {row["position"] for row in written}
    if any(
        row["position"] < last_position and row["position"] not in written_positions
        for row in event_stream
    ):
        raise ObjectNotFoundError(
            f"`{part_of.__name__}` object with identifier {identifier} has an "
            f"event written after {as_of} before position {last_position}, so "
            "its state at that time cannot be loaded from a pruned stream."
        )


class EventStore:
    """The framework's view of the domain's event-store adapter.

    `domain.event_store` returns one, and `domain.init()` builds its adapter.

    Args:
        domain: The domain whose configuration names the adapter.

    Raises:
        ConfigurationError: A method that needs the adapter runs before
            `domain.init()` builds it. The error
            carries the code `CONFIG_EVENT_STORE_NOT_INITIALIZED`. `close` and
            the static `category` need no adapter and do not raise
            `ConfigurationError`.
    """

    def __init__(self, domain: Domain) -> None:
        self.domain: Domain = domain
        self._adapter: EventStorePort | None = None

    def close(self) -> None:
        """Close the adapter and release its connections.

        The service keeps its reference to the adapter, so a test can still use
        the domain after ``Engine.shutdown()``.
        """
        if self._adapter is not None:
            self._adapter.close()
            logger.debug("Event store closed")

    def _build_adapter(self) -> EventStorePort:
        configured_event_store = self.domain.config["event_store"]
        event_store_cls = event_store_registry.get(configured_event_store["provider"])
        # A domain has one event store, so its adapter is always named "default".
        adapter: EventStorePort = event_store_cls(
            "default", self.domain, configured_event_store
        )
        return adapter

    def _initialize(self) -> None:
        """Build the adapter from the current config, closing the earlier one.

        A database provider keeps the tables an earlier ``sql`` store that
        shared it added to its ``metadata``. Rebuild the providers first, as
        ``Domain._initialize`` does, when the store config changes.
        """
        logger.debug("Initializing Event Store...")

        # Repeated ``domain.init()`` calls would otherwise exhaust the connection
        # pool.
        if self._adapter is not None:
            self._adapter.close()

        self._adapter = self._build_adapter()

    def _require_adapter(self) -> EventStorePort:
        if self._adapter is None:
            raise ConfigurationError(
                "Event store is not initialized. Call `domain.init()` first.",
                code=DiagnosticCode.CONFIG_EVENT_STORE_NOT_INITIALIZED,
                location="EventStore._require_adapter",
            )
        return self._adapter

    def _appends_outside_uow(self) -> bool:
        """Return whether an append commits on its own connection, outside the active Unit of Work.

        Only an adapter that can join a Unit of Work's transaction defines
        ``_appends_outside_uow``. Every other adapter appends outside it.
        """
        appends_outside = getattr(self._require_adapter(), "_appends_outside_uow", None)
        return True if appends_outside is None else bool(appends_outside())

    @property
    def capabilities(self) -> EventStoreCapabilities:
        """The guarantees the adapter makes."""
        return self._require_adapter().capabilities

    def clear(self) -> None:
        """Delete every message. Test-harness use only."""
        self._require_adapter().clear()

    def ping(self) -> bool:
        """Return whether the store answers."""
        return self._require_adapter().ping()

    def health(self) -> EventStoreHealth:
        """Return the store's health record."""
        return self._require_adapter().health()

    def get_connection(self) -> object:
        """Return the adapter's native client, or `None` for an adapter without one."""
        return self._require_adapter().get_connection()

    def _write_message(
        self,
        stream_name: str,
        message_type: str,
        data: Mapping[str, Any],
        metadata: Mapping[str, Any] | None = None,
        expected_version: int | None = None,
    ) -> int | None:
        return self._require_adapter().write_message(
            stream_name, message_type, data, metadata, expected_version
        )

    def _get_last_stream_message(self, stream_name: str) -> RawMessage | None:
        return self._require_adapter().get_last_stream_message(stream_name)

    def _stream_ids(self, category: str) -> list[str]:
        return self._require_adapter().stream_ids(category)

    def _get_all_messages(
        self, position: int = 0, limit: int = 1000
    ) -> list[RawMessage]:
        return self._require_adapter().get_all_messages(position, limit)

    def _get_category_messages(
        self, category: str, position: int = 0, limit: int = 1000
    ) -> list[RawMessage]:
        return self._require_adapter().get_category_messages(category, position, limit)

    def _get_stream_messages(
        self, stream_name: str, position: int = 0, limit: int = 1000
    ) -> list[RawMessage]:
        return self._require_adapter().get_stream_messages(stream_name, position, limit)

    def _read_raw(
        self, stream: str, position: int = 0, limit: int = 1000
    ) -> list[RawMessage]:
        adapter = self._require_adapter()
        if stream == "$all":
            return adapter.get_all_messages(position, limit)
        if "-" not in stream:
            return adapter.get_category_messages(stream, position, limit)
        return adapter.get_stream_messages(stream, position, limit)

    def _read_last_raw(self, stream: str) -> RawMessage | None:
        adapter = self._require_adapter()
        if stream == "$all":
            return adapter.get_last_message()
        if "-" not in stream:
            return adapter.get_last_category_message(stream)
        return adapter.get_last_stream_message(stream)

    @staticmethod
    def category(stream: str) -> str:
        """Return the category of ``stream``: the part before the first ``-``.

        Returns ``""`` for an empty or ``None`` stream name.
        """
        if not stream:
            return ""

        stream_category, _, _ = stream.partition("-")
        return stream_category

    def read(self, stream: str, position: int = 0, limit: int = 1000) -> list[Message]:
        """Return up to ``limit`` messages of ``stream`` from ``position``.

        ``stream`` is ``$all``, a category, or a ``category-id`` stream. Snapshot
        rows count toward ``limit`` and are left out of the result.
        """
        messages, _ = self._read_with_snapshot_positions(
            stream, position=position, limit=limit
        )
        return messages

    def _read_with_snapshot_positions(
        self, stream: str, position: int = 0, limit: int = 1000
    ) -> tuple[list[Message], list[int]]:
        """Read like ``read``, and also return where the skipped snapshot rows sat.

        Returns the deserialized messages in store order, and the
        ``global_position`` of every snapshot row the read skipped. A snapshot
        row with no ``global_position`` is left out of the position list.
        """
        raw_messages = self._read_raw(stream, position=position, limit=limit)

        # Skip snapshot rows: they carry an aggregate's state with no metadata,
        # so they are neither events nor commands and would raise on deserialize.
        # A scope that spans snapshot streams (``$all``, a ``:snapshot-`` stream)
        # would otherwise fail the whole read.
        messages: list[Message] = []
        snapshot_positions: list[int] = []
        for raw_message in raw_messages:
            if _is_snapshot_row(raw_message):
                global_position = raw_message.get("global_position")
                if global_position is not None:
                    snapshot_positions.append(global_position)
            else:
                messages.append(Message.deserialize(raw_message))
        return messages, snapshot_positions

    def read_all(
        self, stream: str = "$all", *, page_size: int = 1000
    ) -> Iterator[Message]:
        """Yield every message in ``stream``, reading the store page by page.

        A single ``read`` returns at most ``limit`` rows. A projection rebuild or
        a backup needs every row and calls this method.
        Memory use stays bounded whatever the size of the stream. Snapshot rows
        are skipped, so only events and commands are yielded.

        Args:
            stream: ``$all``, a category, or a ``category-id`` stream.
            page_size: Rows to read from the store per page.

        Yields:
            Every `Message` in ``stream``, in read order, with no gaps and
            no duplicates across page boundaries.

        Raises:
            IncorrectUsageError: A stored row is missing its position.
        """
        for raw_message in self._read_all_raw(stream, page_size=page_size):
            yield Message.deserialize(raw_message)

    def _read_all_raw(
        self, stream: str = "$all", *, page_size: int = 1000
    ) -> Iterator[RawMessage]:
        """Yield the non-snapshot raw rows of ``stream``, paging like ``read_all``.

        A caller filters the raw rows on a field such as ``type``, then
        deserializes only the rows it keeps.
        """
        # A float or ``None`` would reach the adapter's row limit. There it would
        # page oddly or raise a ``TypeError`` far from the cause. ``True`` is an
        # ``int`` equal to 1, which is harmless.
        if not isinstance(page_size, int) or page_size < 1:
            raise IncorrectUsageError(
                f"`page_size` must be a positive integer, got {page_size!r}"
            )

        # A category read, including ``$all``, pages by ``global_position``. One
        # stream pages by its own ``position``. ``category(stream)`` equals
        # ``stream`` only for a category or ``$all``.
        pages_by_global_position = stream == self.category(stream)

        cursor = 0
        while True:
            raw_page = self._read_raw(stream, position=cursor, limit=page_size)
            for raw_message in raw_page:
                if _is_snapshot_row(raw_message):
                    continue
                yield raw_message

            # A short page means the store has no more rows. The loop tests the
            # raw count, because skipped snapshots shorten the yielded count of a
            # full page.
            if len(raw_page) < page_size:
                return

            cursor = _next_cursor(raw_page[-1], pages_by_global_position)

    def read_last_message(self, stream: str) -> Message | None:
        """Return the newest event or command of ``stream``, or ``None``."""
        raw_message = self._read_last_raw(stream)
        if raw_message is None:
            return None

        # A snapshot row has no metadata and raises on deserialize. Only a
        # ``$all`` read, such as outbox reconciliation, can end on one. A stream
        # or category read filters to ``{category}-`` and never sees a
        # ``{category}:snapshot-`` row.
        if _is_snapshot_row(raw_message):
            raw_message = self._last_non_snapshot_message(stream, raw_message)
            if raw_message is None:
                return None

        return Message.deserialize(raw_message)

    def _last_non_snapshot_message(
        self, stream: str, tail: RawMessage
    ) -> RawMessage | None:
        """Return the newest event or command row in ``stream`` at or before ``tail``.

        The scan reads back from ``tail``, one window of ``_SNAPSHOT_TAIL_WINDOW``
        global positions at a time. Skipping a trailing snapshot then costs one
        read near the tail. In a store larger than one window, the scan still
        returns the newest such row. Within a window, the scan picks the newest row by
        ``global_position``, because some adapters read ``$all`` with no
        ``ORDER BY``.
        """
        hi: int = tail.get("global_position", -1)
        while hi >= 0:
            low = max(0, hi - _SNAPSHOT_TAIL_WINDOW + 1)
            # ``_read_raw`` returns rows with ``global_position >= low`` in
            # ascending order, and ``[low, hi]`` spans at most one window, so
            # one read covers the range. The read returns rows past ``tail`` when
            # the range has gaps. The ``<= hi`` filter drops them.
            candidates = [
                raw_message
                for raw_message in self._read_raw(
                    stream, position=low, limit=_SNAPSHOT_TAIL_WINDOW
                )
                if raw_message.get("global_position", -1) <= hi
                and not _is_snapshot_row(raw_message)
            ]
            if candidates:
                return max(candidates, key=lambda m: m.get("global_position", -1))
            if low == 0:
                return None
            hi = low - 1
        return None

    def category_head_position(self, category: str) -> int:
        """Return the ``global_position`` of the newest row in ``category``.

        For ``$all`` the row can be a snapshot row, because this reads raw rows
        and skips nothing.

        Subscription lag monitoring uses it to find how far a subscription is
        behind the head of its category.

        Args:
            category: A category, such as ``test::user``, or ``$all`` for the
                whole store. A stream name, such as ``test::user-1``, gives
                the newest row of that one stream.

        Returns:
            The ``global_position`` of the newest row, or ``-1`` when the
            category has no rows.
        """
        # A subscription whose category names one stream passes that stream
        # here. Message DB finds no category of that name, so a name with a
        # ``-`` reads the one stream.
        message = self._read_last_raw(category)
        return message["global_position"] if message else -1

    def append(self, message_object: BaseEvent | BaseCommand) -> int | None:
        """Write an event or command to its stream and return its stream position.

        Returns ``None`` when the adapter holds the message to write when the
        active Unit of Work commits.

        Raises:
            ExpectedVersionError: When the message carries an expected version
                that is not the stream's current version. Nothing is written.
        """
        adapter = self._require_adapter()
        tracer = self.domain.tracer

        with tracer.start_as_current_span(
            "protean.event_store.append",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            message = Message.from_domain_object(message_object)
            assert message.metadata is not None, "Message metadata cannot be None"

            stream = message.metadata.headers.stream
            message_type = message.metadata.headers.type
            assert stream is not None, "Message stream cannot be None"
            assert message_type is not None, "Message type cannot be None"

            span.set_attribute("protean.event_store.stream", stream)
            span.set_attribute("protean.event_store.message_type", message_type)

            try:
                position = adapter.write_message(
                    stream,
                    message_type,
                    message.data,
                    metadata=message.metadata.to_dict(),
                    expected_version=message.metadata.domain.expected_version
                    if message.metadata.domain
                    else None,
                )

                if position is not None:
                    span.set_attribute("protean.event_store.position", position)
                return position
            except Exception as exc:  # marks the span as failed, then re-raises
                set_span_error(span, exc)
                raise

    def load_aggregate(
        self,
        part_of: type[BaseAggregate],
        identifier: str,
        *,
        at_version: int | None = None,
        as_of: datetime | None = None,
    ) -> BaseAggregate | None:
        """Load an aggregate by replaying its events.

        By default, rebuilds the aggregate in its current (latest) state. When
        ``at_version`` or ``as_of`` is given, rebuilds its state at that point
        in history.

        Args:
            part_of: The EventSourced Aggregate's class.
            identifier: Unique aggregate identifier.
            at_version: Reconstitute to this exact version (0-indexed).
                Version 0 is the state after the first event.
            as_of: Reconstitute the aggregate as of this timestamp.
                Only events written on or before ``as_of`` are applied.

        Returns:
            The aggregate, or ``None`` when its stream holds no events.

        Raises:
            ObjectNotFoundError: If ``at_version`` is past the aggregate's latest
                version, or no event was written on or before ``as_of``. Also
                when the version asked for needs events that ``protean
                eventstore prune`` deleted and no snapshot covers it.
            ValidationError: If the identifier field holds a ``UUID`` and
                ``identifier`` is not a UUID, or if it is the added ``id`` on an
                ``integer`` domain and ``identifier`` is neither an ``int`` nor
                digit text. An ``identifier`` of ``None`` does not raise it. Also
                if the rebuilt aggregate fails a field check or a ``post``
                invariant. The load then writes no snapshot.
        """
        # The stream name carries the identity's canonical text, so upper-case
        # UUID text finds the same stream.
        identifier = identity_value(id_field(part_of), identifier)
        if as_of is not None:
            return self._load_aggregate_as_of(part_of, identifier, as_of)
        if at_version is not None:
            return self._load_aggregate_at_version(part_of, identifier, at_version)
        return self._load_aggregate_current(part_of, identifier)

    def _read_stream_fully(
        self,
        stream: str,
        start_position: int = 0,
        max_rows: int | None = None,
        *,
        page_size: int = 1000,
    ) -> deque[RawMessage]:
        """Read ``stream`` from ``start_position``, one page at a time.

        One ``_read_raw`` returns at most one page. A stream can hold more events
        than that, and a single read would then rebuild an incomplete aggregate.
        ``max_rows`` reads only a prefix, and ``None`` reads to the end. A read
        shorter than one page costs one ``_read_raw``.
        """
        rows: deque[RawMessage] = deque()
        position = start_position
        while max_rows is None or len(rows) < max_rows:
            batch = (
                page_size if max_rows is None else min(page_size, max_rows - len(rows))
            )
            page = self._read_raw(stream, position=position, limit=batch)
            if not page:
                break
            rows.extend(page)
            if len(page) < batch:
                break
            position = page[-1]["position"] + 1
        return rows

    def _load_aggregate_current(
        self, part_of: type[BaseAggregate], identifier: str
    ) -> BaseAggregate | None:
        """Load the aggregate at its latest version.

        The load writes a new snapshot once the events past the last snapshot
        reach the domain's ``snapshot_threshold``.
        """
        adapter = self._require_adapter()
        snapshot_message = adapter.get_last_stream_message(
            f"{part_of.meta_.stream_category}:snapshot-{identifier}"
        )

        aggregate: BaseAggregate | None = None
        position_in_snapshot: int = 0
        event_stream: deque[RawMessage] = deque()

        if snapshot_message:
            try:
                aggregate = _rebuild_snapshot(part_of, snapshot_message["data"] or {})
            except ValidationError as exc:
                # The snapshot predates the current schema (a field was
                # renamed, removed, or newly required), so it no longer
                # constructs. A snapshot is a rebuildable cache over the
                # authoritative event stream, so discard it, log a warning, and
                # fall back to a full replay below, which raises on a pruned
                # stream. Treating it as absent also lets the threshold check
                # rewrite a fresh snapshot.
                _log_snapshot_discarded(part_of, identifier, exc)
                snapshot_message = None
            else:
                position_in_snapshot = aggregate._version
                stream = f"{part_of.meta_.stream_category}-{identifier}"
                event_stream = self._read_stream_fully(
                    stream, start_position=aggregate._version + 1
                )
                _check_not_pruned(part_of, stream, event_stream, aggregate._version + 1)
                _apply_after_snapshot(aggregate, event_stream)

        if aggregate is None:
            stream = f"{part_of.meta_.stream_category}-{identifier}"
            event_stream = self._read_stream_fully(stream)

            if not event_stream:
                return None

            _check_not_pruned(part_of, stream, event_stream)
            events: list[BaseEvent | BaseCommand] = [
                Message.deserialize(event_message).to_domain_object()
                for event_message in event_stream
            ]

            aggregate = part_of.from_events(events)

        # The snapshot write runs inline, because the aggregate is already in
        # memory and the write goes to its own snapshot stream.
        if (
            snapshot_message
            and len(event_stream) > 1
            and (
                event_stream[-1]["position"] - position_in_snapshot
                >= self.domain.config["snapshot_threshold"]
            )
        ) or (
            not snapshot_message
            and len(event_stream) >= self.domain.config["snapshot_threshold"]
        ):
            # A snapshot row carries only the aggregate's data and no metadata.
            # The load builds the aggregate from that data directly. The write
            # needs no filler values for ``Metadata``.
            self._write_snapshot(part_of, identifier, aggregate)

        return aggregate

    def _load_aggregate_at_version(
        self,
        part_of: type[BaseAggregate],
        identifier: str,
        at_version: int,
    ) -> BaseAggregate | None:
        """Load the aggregate at ``at_version``, counting the first event as version 0.

        The load starts from the latest snapshot when its version is at most
        ``at_version``, and writes no snapshot.
        """
        stream = f"{part_of.meta_.stream_category}-{identifier}"
        aggregate = _aggregate_from_snapshot(
            self, part_of, identifier, stream, at_version
        )

        if aggregate is None:
            aggregate = _aggregate_from_events(self, part_of, stream, at_version)
            if aggregate is None:
                return None

        if aggregate._version < at_version:
            raise ObjectNotFoundError(
                f"`{part_of.__name__}` object with identifier {identifier} "
                f"does not have version {at_version}. "
                f"Latest version is {aggregate._version}."
            )

        return aggregate

    def _load_aggregate_as_of(
        self,
        part_of: type[BaseAggregate],
        identifier: str,
        as_of: datetime,
    ) -> BaseAggregate | None:
        """Load the aggregate from the events written at or before ``as_of``.

        The load reads the stream from position 0 and ignores snapshots. On a
        pruned stream it loads, as ``at_version`` does, the version of the
        last event written at or before ``as_of``.

        Raises:
            ObjectNotFoundError: No event was written on or before ``as_of``.
                On a pruned stream, also when the event after that one was
                pruned, a kept event before it was written after ``as_of``,
                or no snapshot covers that version.
        """
        stream = f"{part_of.meta_.stream_category}-{identifier}"
        event_stream = self._read_stream_fully(stream)

        if not event_stream:
            return None

        filtered_messages = _written_by(event_stream, as_of)

        if _first_missing_position(event_stream) is not None:
            if not filtered_messages:
                _check_not_pruned(part_of, stream, event_stream)
            last = filtered_messages[-1]
            # An event pruned right after ``last`` may predate ``as_of``, so the
            # version at ``as_of`` is known only when the next event was kept.
            following = [
                row for row in event_stream if row["position"] > last["position"]
            ]
            _check_not_pruned(
                part_of, stream, deque([last, *following[:1]]), last["position"]
            )
            _check_written_in_order(
                part_of, identifier, event_stream, filtered_messages, as_of
            )
            return self._load_aggregate_at_version(
                part_of, identifier, last["position"]
            )

        if not filtered_messages:
            raise ObjectNotFoundError(
                f"`{part_of.__name__}` object with identifier {identifier} "
                f"has no events on or before {as_of}."
            )

        events = [
            Message.deserialize(msg).to_domain_object() for msg in filtered_messages
        ]
        aggregate = part_of.from_events(events)

        return aggregate

    def create_snapshot(self, part_of: type[BaseAggregate], identifier: str) -> bool:
        """Create a snapshot for a specific event-sourced aggregate instance.

        Rebuilds the aggregate from its full event stream and writes its current
        state to the snapshot stream. The snapshot is written whatever the
        snapshot threshold.

        Args:
            part_of: The EventSourced Aggregate class.
            identifier: Unique aggregate identifier.

        Returns:
            True if a snapshot was created.

        Raises:
            IncorrectUsageError: If the aggregate is not event-sourced.
            ObjectNotFoundError: If no events exist for the given identifier,
                or ``protean eventstore prune`` has trimmed its stream.
            ValidationError: If the identifier field holds a ``UUID`` and
                ``identifier`` is not a UUID, or if it is the added ``id`` on an
                ``integer`` domain and ``identifier`` is neither an ``int`` nor
                digit text. An ``identifier`` of ``None`` does not raise it. Also
                if the rebuilt aggregate fails a field check or a ``post``
                invariant. No snapshot is then written.
        """
        self._require_adapter()
        if not part_of.meta_.is_event_sourced:
            raise IncorrectUsageError(
                f"`{part_of.__name__}` is not an event-sourced aggregate"
            )

        identifier = identity_value(id_field(part_of), identifier)
        aggregate = part_of.from_events(self._full_stream_events(part_of, identifier))
        self._write_snapshot(part_of, identifier, aggregate)

        return True

    def _full_stream_events(
        self, part_of: type[BaseAggregate], identifier: str
    ) -> list[BaseEvent | BaseCommand]:
        """Read every event of one aggregate.

        Raises:
            ObjectNotFoundError: The stream holds no event, or ``protean
                eventstore prune`` has trimmed it.
        """
        # The rebuild reads only events and ignores any existing snapshot.
        stream = f"{part_of.meta_.stream_category}-{identifier}"
        event_stream = self._read_stream_fully(stream)

        if not event_stream:
            raise ObjectNotFoundError(
                f"`{part_of.__name__}` object with identifier {identifier} "
                f"does not exist."
            )

        # A rebuild of a pruned stream would overwrite the snapshot, the only
        # record of the pruned events, with the wrong state.
        _check_not_pruned(part_of, stream, event_stream)
        return [Message.deserialize(msg).to_domain_object() for msg in event_stream]

    def _write_snapshot(
        self, part_of: type[BaseAggregate], identifier: str, aggregate: BaseAggregate
    ) -> None:
        self._require_adapter().write_message(
            f"{part_of.meta_.stream_category}:snapshot-{identifier}",
            SNAPSHOT_TYPE,
            rebuild_values(aggregate),
        )

    def create_snapshots(self, part_of: type[BaseAggregate]) -> int:
        """Create snapshots for all instances of an event-sourced aggregate.

        Discovers all unique aggregate identifiers in the stream category,
        then creates a snapshot for each. A stream that ``protean eventstore
        prune`` has trimmed keeps its snapshot, is logged as a warning, and is
        left out of the count. So is a stream whose rebuilt aggregate fails a
        field check or a ``post`` invariant, or whose invariant raises any other
        error in that check, and a stream whose ``@apply`` handler raises
        ``ValidationError`` or ``ObjectNotFoundError``. Any other error that a
        handler raises ends the run.

        Args:
            part_of: The EventSourced Aggregate class

        Returns:
            Number of snapshots created.

        Raises:
            IncorrectUsageError: If the aggregate is not event-sourced.
        """
        adapter = self._require_adapter()
        if not part_of.meta_.is_event_sourced:
            raise IncorrectUsageError(
                f"`{part_of.__name__}` is not an event-sourced aggregate"
            )

        identifiers = adapter.stream_ids(part_of.meta_.stream_category)

        # With ``fact_events`` on, persisting also writes ``{category}-fact-{id}``
        # streams in the same category. These streams hold fact events, and the
        # aggregate has no ``@apply`` handler for them. For an aggregate with
        # ``fact_events`` on, the filter also skips an ordinary instance whose
        # identifier starts with ``fact-``.
        if part_of.meta_.fact_events:
            identifiers = [
                identifier
                for identifier in identifiers
                if not _is_fact_stream_identifier(identifier)
            ]

        count = 0
        for identifier in identifiers:
            count += self._create_snapshot_or_warn(part_of, identifier)

        return count

    def _create_snapshot_or_warn(
        self, part_of: type[BaseAggregate], identifier: str
    ) -> bool:
        """Write one snapshot of a bulk run, or log a warning and return ``False``."""
        try:
            identifier = identity_value(id_field(part_of), identifier)
            aggregate = part_of._replay(self._full_stream_events(part_of, identifier))
        except ObjectNotFoundError as exc:
            logger.warning("Snapshot not rebuilt: %s", exc.args[0])
            return False
        except ValidationError as exc:
            _log_failed_check(part_of, identifier, exc)
            return False
        try:
            aggregate._check_replayed_state()
        except Exception as exc:  # noqa: BLE001 - an invariant can raise any error
            _log_failed_check(part_of, identifier, exc)
            return False
        self._write_snapshot(part_of, identifier, aggregate)
        return True

    def trace_causation(self, message_id: str | Message) -> list[Message]:
        """Return the causation chain from the root message down to ``message_id``.

        Args:
            message_id: A Protean message ID string (``headers.id``) or
                a `Message` object.

        Returns:
            `Message` objects in causal order, root first and the given message
            last. Empty when ``message_id`` is a `Message` the store does not
            hold.

        Raises:
            ValueError: ``message_id`` is a string that no message in the
                store has, or a `Message` with no ``headers.id``. The method
                never looks up a `Message`, so one the store does not hold
                raises nothing.
        """
        return causation.trace_causation(self._require_adapter(), message_id)

    def trace_effects(
        self, message_id: str | Message, *, recursive: bool = True
    ) -> list[Message]:
        """Return the messages caused by ``message_id``.

        Args:
            message_id: A Protean message ID string (``headers.id``) or
                a `Message` object.
            recursive: ``True`` returns the full subtree of effects, and
                ``False`` returns only the direct children.

        Returns:
            `Message` objects caused by the given message, ordered by
            ``global_position``. The given message itself is not included.

        Raises:
            ValueError: ``message_id`` is a string that no message in the
                store has, or a `Message` with no ``headers.id``. The method
                never looks up a `Message`, so one the store does not hold
                raises nothing.
        """
        return causation.trace_effects(
            self._require_adapter(), message_id, recursive=recursive
        )

    def build_causation_tree(self, correlation_id: str) -> CausationNode | None:
        """Build the full causation tree for ``correlation_id``.

        Returns:
            Root [`CausationNode`][protean.infra.causation.CausationNode] with
            children, or ``None`` if no messages found.
        """
        return causation.build_causation_tree(self._require_adapter(), correlation_id)

    def verify(self) -> IntegrityReport:
        """Check the store's internal invariants and report every violation.

        Reads the whole store and changes nothing. See
        [`protean.infra.integrity.verify`][protean.infra.integrity.verify] for
        the invariants it checks.

        Returns:
            An [`IntegrityReport`][protean.infra.integrity.IntegrityReport] of
            the violations found. ``ok`` is ``True`` when there are none.
        """
        return integrity.verify(self._require_adapter())
