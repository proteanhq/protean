"""Event store subscription with tracking and recovery of failed positions."""

import asyncio
import contextlib
import logging
import math
import os
import secrets
import socket
import time
from collections.abc import Iterable
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Any, NamedTuple, override
from uuid import uuid4

from protean.core.command_handler import BaseCommandHandler
from protean.core.event_handler import BaseEventHandler
from protean.exceptions import ConfigurationError
from protean.port.event_store import row_data
from protean.utils import checkpoint_trace, fqn, recovery_trace
from protean.utils.backoff import AdaptiveBackoff
from protean.utils.dlq import failed_positions_stream, recovery_checkpoint_stream
from protean.utils.eventing import Message, MessageType, Metadata
from protean.utils.idempotency import ACCEPTED, SUCCESS

from . import BaseSubscription

if TYPE_CHECKING:
    from protean.infra.event_store import EventStore
    from protean.server.engine import Engine

    from .profiles import SubscriptionConfig

logger = logging.getLogger(__name__)

# The longest wait between reads of an idle subscription when the domain sets
# no ``max_tick_interval`` under ``[server.event_store_subscription]``.
DEFAULT_MAX_TICK_INTERVAL = 1.0

# The wait after the first empty read when ``tick_interval`` is 0, so the idle
# wait has a non-zero value to double from.
IDLE_BACKOFF_START = 0.01


class FailedPositionStatus(StrEnum):
    """Status of a failed position record in the event store."""

    FAILED = "Failed"
    RESOLVED = "Resolved"
    EXHAUSTED = "Exhausted"
    PURGED = "Purged"


class ReplayOutcome(StrEnum):
    """What ``EventStoreSubscription.replay_exhausted`` did with a position.

    ``RESOLVED``: the engine reported the message handled, and a ``Resolved`` record was
    written. That is normally a handler success. ``replay_exhausted`` describes the one
    case where the engine skipped the command instead. ``REOPENED``: the handler ran and
    failed again, and a fresh ``Failed`` record was written. ``EXPIRED``: the event is a
    command past its deadline. It was not dispatched, and nothing was written. The
    position stays ``Exhausted`` for the operator to purge.
    """

    RESOLVED = "resolved"
    REOPENED = "reopened"
    EXPIRED = "expired"


def reconstruct_unresolved(
    event_store: "EventStore",
    recovery_checkpoint_stream: str,
    failed_positions_stream: str,
    *,
    page_size: int = 1000,
) -> tuple[dict[int, dict[str, Any]], int, int]:
    """Rebuild the set of failed positions still awaiting recovery.

    Starts from the recovery checkpoint's ``unresolved`` snapshot and merges every
    failed-positions record written after its watermark. A ``Failed`` record adds or
    updates a position. A ``Resolved``, ``Exhausted`` or ``Purged`` record removes
    it. The failed stream is read to its end, ``page_size`` records at a time.

    A checkpoint whose watermark sits ahead of the failed stream, as a restore can
    leave it, is trusted as it is. ``checkpoint_ahead_of_failed_stream`` detects
    that state.

    Returns:
        The unresolved set (``global_position`` -> ``{retry_count, stream_name,
        stream_position}``), the watermark just past the last failed-stream record
        read, and the number of failed-stream records read.

    Raises:
        ValueError: If a full page ends in a record with no per-stream position, or
            the per-stream position does not move forward between pages.
    """
    watermark, unresolved = _load_recovery_checkpoint(
        event_store, recovery_checkpoint_stream
    )

    cursor = watermark
    records_read = 0
    # Read every page to the end: a single capped read would leave out later
    # records. Memory stays bounded by the number of distinct unresolved
    # positions, since each record only adds or removes one key.
    while True:
        page = event_store.read(
            failed_positions_stream, position=cursor, limit=page_size
        )
        if not page:
            break
        for msg in page:
            _merge_failed_position_record(unresolved, msg)
        records_read += len(page)
        short_page = len(page) < page_size

        next_cursor = _next_failed_page_cursor(
            page, cursor, short_page, failed_positions_stream
        )
        if next_cursor is None:
            break
        watermark = next_cursor
        cursor = next_cursor
        if short_page:
            break

    return unresolved, watermark, records_read


def _load_recovery_checkpoint(
    event_store: "EventStore", recovery_checkpoint_stream: str
) -> tuple[int, dict[int, dict[str, Any]]]:
    """Return the recovery checkpoint's watermark and ``unresolved`` snapshot.

    Returns ``(0, {})`` when the stream holds no checkpoint, and a watermark of
    0 when the stored one is not an integer.
    """
    checkpoint = event_store._get_last_stream_message(recovery_checkpoint_stream)
    if not checkpoint:
        return 0, {}

    stored_watermark = row_data(checkpoint).get("watermark", 0)
    # A corrupt checkpoint can carry a non-integer watermark (a float, a
    # string, or a bool, which is an int subclass). Used as a read cursor it
    # would skip failed-position records: a store compares 1.5 or True against
    # integer positions, so it reads past position 0 (and 1) and returns an
    # incomplete set as if clean. Treat any non-integer watermark like a
    # missing one and re-read the whole failed stream from the start, which
    # rebuilds the set from the authoritative records rather than trusting the
    # corrupt cursor.
    if isinstance(stored_watermark, bool) or not isinstance(stored_watermark, int):
        watermark = 0
    else:
        watermark = stored_watermark
    snapshot = row_data(checkpoint).get("unresolved", {})
    return watermark, {int(pos): info for pos, info in snapshot.items()}


def _merge_failed_position_record(
    unresolved: dict[int, dict[str, Any]], msg: Message
) -> None:
    """Apply one failed-positions record to ``unresolved`` in place.

    A ``Failed`` record adds or updates its position. A ``Resolved``,
    ``Exhausted`` or ``Purged`` record removes it. A record with no position or
    no type changes nothing.
    """
    pos = msg.data.get("position")
    headers = msg.metadata.headers if msg.metadata else None
    record_type = headers.type if headers else None
    if pos is None or record_type is None:
        return
    if record_type in (
        FailedPositionStatus.RESOLVED.value,
        FailedPositionStatus.EXHAUSTED.value,
        FailedPositionStatus.PURGED.value,
    ):
        unresolved.pop(pos, None)
    elif record_type == FailedPositionStatus.FAILED.value:
        unresolved[pos] = {
            "retry_count": msg.data.get("retry_count", 0),
            "stream_name": msg.data.get("stream_name"),
            "stream_position": msg.data.get("stream_position"),
        }


def _next_failed_page_cursor(
    page: list[Message], cursor: int, short_page: bool, failed_positions_stream: str
) -> int | None:
    """Return the read cursor just past ``page``.

    Returns ``None`` when the last record of a short page carries no per-stream
    position, which ends the read with the current watermark.

    Raises:
        ValueError: If a full page ends in a record with no per-stream position,
            or the cursor does not move forward.
    """
    last = page[-1]
    event_store = last.metadata.event_store if last.metadata else None
    if event_store is None or event_store.position is None:
        if short_page:
            # Pagination is already complete (a short page is the last one),
            # so there is no next page to fetch and no cursor advance is
            # needed. Stop with the current watermark: the records here are
            # already merged, and a next rebuild re-reads from it. This keeps a
            # single malformed trailing record from failing subscription
            # startup.
            return None
        # A full page whose last record has no per-stream position cannot
        # advance the cursor, and more records could follow. Stopping here
        # would silently return a partial reconstruction as if the stream had
        # been read to the end. Raise instead, so ``protean recover`` reports
        # the subscription unverified rather than passing or resetting an
        # incomplete set.
        raise ValueError(
            f"Failed-positions record in {failed_positions_stream!r} carries "
            f"no per-stream position; cannot page the recovery stream."
        )
    next_cursor = event_store.position + 1
    if next_cursor <= cursor:
        # The cursor did not move forward (a non-monotonic or duplicate
        # position). On a full page, the loop would re-read the same page forever.
        # The function raises instead, and the caller reports the subscription
        # unverified.
        raise ValueError(
            f"Failed-positions stream {failed_positions_stream!r} did not "
            f"advance past position {cursor}; cannot page the recovery stream."
        )
    return next_cursor


def write_recovery_checkpoint_record(
    event_store: "EventStore",
    recovery_checkpoint_stream: str,
    stream_category: str,
    time_iso: str,
    watermark: int,
    unresolved: dict[int, dict[str, Any]],
) -> None:
    """Write one recovery ``Checkpoint`` record.

    Holds the ``watermark`` and the ``unresolved`` snapshot (its integer keys
    serialized to strings for JSON). Both the subscription's rebuild and
    ``protean recover --reset-beyond-head`` write the checkpoint through this one
    function, so the record shape stays a single definition.
    """
    snapshot = {str(pos): info for pos, info in unresolved.items()}
    event_store._write_message(
        recovery_checkpoint_stream,
        "Checkpoint",
        {
            "watermark": watermark,
            "unresolved": snapshot,
        },
        metadata={
            "headers": {
                "id": str(uuid4()),
                "type": "Checkpoint",
                "time": time_iso,
                "stream": recovery_checkpoint_stream,
            },
            "domain": {
                "kind": MessageType.READ_POSITION.value,
                "origin_stream": stream_category,
            },
        },
    )


def write_recovery_status_record(
    event_store: "EventStore",
    failed_positions_stream: str,
    stream_category: str,
    time_iso: str,
    position: int,
    status: FailedPositionStatus,
    retry_count: int,
    message_type: str = "unknown",
    message_id: str = "unknown",
    stream_name: str | None = None,
    stream_position: int | None = None,
) -> None:
    """Append one recovery status record (Resolved, Exhausted, or Purged).

    The ``failed-*`` streams are append-only, so a resolution never rewrites or
    deletes history: it appends a new record whose ``type`` header is the status.
    ``stream_name``/``stream_position`` mirror the ``Failed`` record so the record
    still points at the failing event.

    The subscription's ``_write_recovery_status`` delegates here (off a worker
    thread), and ``protean eventstore dlq purge`` writes its terminal ``Purged``
    marker through this same function without an engine, so the two paths produce
    the identical record shape.
    """
    event_store._write_message(
        failed_positions_stream,
        status.value,
        {
            "position": position,
            "message_type": message_type,
            "message_id": message_id,
            "retry_count": retry_count,
            "stream_name": stream_name,
            "stream_position": stream_position,
        },
        metadata={
            "headers": {
                "id": str(uuid4()),
                "type": status.value,
                "time": time_iso,
                "stream": failed_positions_stream,
            },
            "domain": {
                "kind": MessageType.READ_POSITION.value,
                "origin_stream": stream_category,
            },
        },
    )


def read_recovery_message(
    event_store: "EventStore",
    stream_category: str,
    global_position: int,
    info: dict[str, Any],
) -> list[Message]:
    """Re-read the message a failed position names, the way the recovery pass does.

    Uses the record's specific ``stream_name`` and ``stream_position`` when both
    are present, and otherwise falls back to the category stream at the
    ``global_position``. Returns the message(s) found, empty when the restored
    store no longer holds the message. Both ``run_recovery_pass`` and
    ``protean recover`` locate the message through this one function, so the
    command flags exactly the positions the recovery pass would fail to find (a
    position whose specific stream a restore removed can sit below the
    category-wide head, so comparing the global position to the head alone would
    miss it).
    """
    stream_name = info.get("stream_name")
    stream_position = info.get("stream_position")
    if stream_name and stream_position is not None:
        return event_store.read(stream_name, position=stream_position, limit=1)
    return event_store.read(stream_category, position=global_position, limit=1)


def checkpoint_ahead_of_failed_stream(
    event_store: "EventStore",
    recovery_checkpoint_stream: str,
    failed_positions_stream: str,
) -> bool:
    """Report whether the recovery checkpoint sits ahead of the failed stream.

    Returns True when the checkpoint's stored ``watermark`` is past the
    failed-positions stream's tail (``watermark > tail + 1``). A restore that
    captured the checkpoint stream after the failed stream leaves this state, and
    ``reconstruct_unresolved`` cannot rebuild the unresolved set reliably from it.

    Returns False when the watermark is at or below ``tail + 1``, when there is no
    checkpoint, and when the stored watermark is not an integer.
    """
    checkpoint = event_store._get_last_stream_message(recovery_checkpoint_stream)
    if not checkpoint:
        return False
    stored_watermark = row_data(checkpoint).get("watermark", 0)
    if not isinstance(stored_watermark, int):
        return False
    last_failed = event_store._get_last_stream_message(failed_positions_stream)
    tail = last_failed.get("position") if last_failed else None
    if not isinstance(tail, int):
        tail = -1
    # After a restore truncates the failed stream, it reuses per-stream positions,
    # and the snapshot keeps no record of resolved positions. Re-reading the
    # surviving records could then bring back a resolved position or miss one
    # appended after the restore.
    return stored_watermark > tail + 1


class EventStoreSubscription(BaseSubscription):
    """Subscription to an event store stream, with recovery of failed positions.

    Reads messages from a stream category (for example ``user`` or ``order``) or
    from ``$all``, and dispatches them to the handler. It tracks its read position,
    filters on the origin stream, and skips messages already processed.

    When a handler fails on a message and recovery is enabled (the default):

    1. A ``Failed`` record is written to the ``failed-{subscriber}-{category}``
       stream. It holds the global position, the message's stream name and
       per-stream position, and the retry count. The record is written before the
       read position moves past the message, so a crash never drops the message
       (see "Recovery of a failed message is crash-safe" in
       ``docs/reference/guarantees.md``).
    2. The read position advances, so one failing message never blocks the
       subscription.
    3. Each poll cycle calls ``maybe_run_recovery()``. Once
       ``recovery_interval_seconds`` has passed since the last pass, it re-reads
       each unresolved position and calls the handler again:

       - On success, a ``Resolved`` record is written and the position is no
         longer tracked.
       - On failure, the retry count goes up and a new ``Failed`` record is
         written.
       - When ``max_retries`` is exceeded, an ``Exhausted`` record is written, the
         position is no longer tracked, and a ``handler.failed`` trace event is
         emitted.

    On restart the subscription rebuilds its unresolved positions from the
    ``recovery-checkpoint-{subscriber}-{category}`` stream and the failed records
    written after it.

    The recovery settings are read from ``domain.toml`` under
    ``[server.event_store_subscription]``:

    - ``max_retries`` (default 3): retry attempts before a position is marked
      exhausted.
    - ``retry_delay_seconds`` (default 1): delay between recovery retries.
    - ``enable_recovery`` (default True): set to False to turn off tracking and
      recovery. A failed message is then dropped.
    - ``recovery_interval_seconds`` (default 30): minimum time between recovery
      passes.
    - ``gap_timeout_seconds`` (default 5): for a ``$all`` subscription, how long to
      wait at a missing lower ``global_position`` before abandoning it as a
      rolled-back gap (see ADR-0025).
    - ``max_tick_interval`` (default 1): the longest wait between reads while the
      subscription finds no new messages. With ``tick_interval`` 0 the wait
      starts at 10 ms after the first empty read. Otherwise it doubles from
      ``tick_interval``. Each further empty read doubles it again, up to this
      cap. A read that returns messages sets the wait back to
      ``tick_interval``. On a category subscription, a read whose messages
      are all dropped by the ``origin_stream`` filter counts as empty. On a
      ``$all`` subscription, a read held back at a gap counts as empty. A ``$all``
      read that moves the cursor counts as a read that returns messages. The
      cursor moves past snapshot rows, an abandoned gap, and messages the
      ``origin_stream`` filter drops. ``0`` keeps the wait at ``tick_interval``. A value
      above 0 and below ``tick_interval`` is ignored with a warning. The
      subscription ignores a value that is not a finite number of 0 or more, logs a
      warning and applies the default.

    A constructor argument named after a recovery setting overrides it for one
    subscription. Each recovery argument left as ``None`` takes its value from
    ``[server.event_store_subscription]`` in the domain config. ``max_tick_interval``
    has no constructor argument.

    Args:
        engine: The Protean engine instance.
        stream_category: The name of the stream to subscribe to.
        handler: The event or command handler.
        messages_per_tick: The number of messages to process per tick.
        position_update_interval: The number of messages to read between writes of
            the read position.
        origin_stream: The name of the origin stream to filter messages.
        tick_interval: The interval between ticks.
        max_retries: Maximum retry attempts before marking as exhausted.
        retry_delay_seconds: Delay between recovery retries.
        enable_recovery: Whether to enable failed position recovery.
        recovery_interval_seconds: How often to run the recovery pass.
        gap_timeout_seconds: For a ``$all`` (cross-category) subscription, how
            long to wait for a missing lower ``global_position`` to commit
            before abandoning it as a rolled-back gap.
    """

    def __init__(
        self,
        engine: "Engine",
        stream_category: str,
        handler: type[BaseEventHandler | BaseCommandHandler],
        messages_per_tick: int = 10,
        position_update_interval: int = 10,
        origin_stream: str | None = None,
        tick_interval: int = 1,
        max_retries: int | None = None,
        retry_delay_seconds: float | None = None,
        enable_recovery: bool | None = None,
        recovery_interval_seconds: float | None = None,
        gap_timeout_seconds: float | None = None,
    ) -> None:
        super().__init__(engine, messages_per_tick, tick_interval)

        self.handler = handler
        self.subscriber_name = fqn(self.handler)
        self.subscriber_class_name = self.handler.__name__

        hostname = socket.gethostname()
        pid = os.getpid()
        random_hex = secrets.token_hex(3)
        self.subscription_id = (
            f"{self.subscriber_class_name}-{hostname}-{pid}-{random_hex}"
        )

        # The engine only ever constructs a subscription after it has initialized its
        # event store. A missing adapter is therefore an error, and the constructor
        # raises.
        event_store = engine.domain.event_store
        if event_store._adapter is None:
            raise ConfigurationError(
                "Event store is not initialized. Cannot create an "
                "EventStoreSubscription before the domain's event store is set up."
            )
        self.event_store: EventStore = event_store
        self.stream_category = stream_category
        self.position_update_interval = position_update_interval
        self.origin_stream = origin_stream

        self.subscriber_stream_name = (
            f"position-{self.subscriber_name}-{stream_category}"
        )
        self.current_position: int = -1
        self.messages_since_last_position_write: int = 0

        server_config = engine.domain.config.get("server", {})
        es_config = server_config.get("event_store_subscription", {})

        self.max_retries: int = (
            max_retries
            if max_retries is not None
            else int(es_config.get("max_retries", 3))
        )
        self.retry_delay_seconds: float = (
            retry_delay_seconds
            if retry_delay_seconds is not None
            else float(es_config.get("retry_delay_seconds", 1))
        )
        self.enable_recovery: bool = (
            enable_recovery
            if enable_recovery is not None
            else bool(es_config.get("enable_recovery", True))
        )
        self.recovery_interval_seconds: float = (
            recovery_interval_seconds
            if recovery_interval_seconds is not None
            else float(es_config.get("recovery_interval_seconds", 30))
        )
        self.gap_timeout_seconds: float = (
            gap_timeout_seconds
            if gap_timeout_seconds is not None
            else float(es_config.get("gap_timeout_seconds", 5))
        )

        # $all (cross-category) gap tracking: the monotonic time each missing
        # global_position at the contiguity frontier was first observed, used to
        # abandon a gap once it exceeds ``gap_timeout_seconds`` (see
        # ``_gap_safe_batch``). Empty for single-category subscriptions.
        self._gap_first_seen: dict[int, float] = {}
        # The last ``_gap_safe_batch`` sets this gap-safe watermark. ``tick``
        # advances the cursor to it after processing. Stays -1 (a no-op) for
        # single-category subscriptions, which never run the gap logic.
        self._gap_watermark: int = -1

        self.failed_positions_stream = failed_positions_stream(
            self.subscriber_name, stream_category
        )
        self.recovery_checkpoint_stream = recovery_checkpoint_stream(
            self.subscriber_name, stream_category
        )
        # In-memory cache of failed position info (populated from event store on init)
        # Maps global_position -> {"retry_count": int, "stream_name": str|None, "stream_position": int|None}
        self._failed_positions: dict[int, dict[str, Any]] = {}
        self._last_recovery_time: float = 0.0

        # Idle backoff: the wait between reads that find no new messages.
        self._max_tick_interval_setting = self._read_max_tick_interval(es_config)
        self._backoff = self._build_backoff(warn=True)

    @classmethod
    def from_config(
        cls,
        engine: "Engine",
        stream_category: str,
        handler: type[BaseEventHandler | BaseCommandHandler],
        config: "SubscriptionConfig",
    ) -> "EventStoreSubscription":
        """Build a subscription from a resolved subscription configuration.

        Takes ``messages_per_tick``, ``position_update_interval``, ``origin_stream`` and
        ``tick_interval`` from ``config``. The recovery settings come from the domain
        config.

        Raises:
            ConfigurationError: If config.subscription_type is not EVENT_STORE.

        Example:
            >>> config = SubscriptionConfig.from_profile(SubscriptionProfile.PROJECTION)
            >>> subscription = EventStoreSubscription.from_config(
            ...     engine, "$all", ProjectionHandler, config
            ... )
        """
        # Import here to avoid circular imports
        from .profiles import SubscriptionType  # noqa: PLC0415

        if config.subscription_type != SubscriptionType.EVENT_STORE:
            raise ConfigurationError(
                f"Cannot create EventStoreSubscription from config with "
                f"subscription_type={config.subscription_type.value}. "
                f"Expected subscription_type=event_store."
            )

        return cls(
            engine=engine,
            stream_category=stream_category,
            handler=handler,
            messages_per_tick=config.messages_per_tick,
            position_update_interval=config.position_update_interval,
            origin_stream=config.origin_stream,
            tick_interval=config.tick_interval,
        )

    @override
    async def initialize(self) -> None:
        """Load the last read position from the event store.

        When recovery is enabled, also rebuild the in-memory retry counts from the
        failed positions stream.
        """
        await self.load_position_on_start()

        if self.enable_recovery:
            await self._rebuild_retry_counts()

    async def load_position_on_start(self) -> None:
        """Set the current position to the last read position in the store.

        With no stored position, the subscription starts at the beginning of the stream.
        """
        last_position = await self.fetch_last_position()
        if last_position > -1:
            self.current_position = last_position
            logger.debug(f"Loaded position {self.current_position} from last message")
        else:
            logger.debug(
                "No previous messages - Starting at the beginning of the stream"
            )

    async def fetch_last_position(self) -> int:
        """Return the last read position from the store, or -1 when none is stored."""
        message = await asyncio.to_thread(
            self.event_store._get_last_stream_message, self.subscriber_stream_name
        )
        if message:
            position: int = row_data(message)["position"]
            return position

        return -1

    async def update_current_position_to_store(self) -> int:
        """Write the current position to the store, only if it is past the stored one.

        Returns:
            The last written position.
        """
        last_written_position = await self.fetch_last_position()
        if last_written_position < self.current_position:
            await self.write_position(self.current_position)

        return last_written_position

    async def update_read_position(self, position: int) -> int:
        """Set the current read position and return it.

        The position is written to the store once ``position_update_interval``
        messages have been read since the last write.
        """
        self.current_position = position
        self.messages_since_last_position_write += 1

        if self.messages_since_last_position_write >= self.position_update_interval:
            await self.write_position(position)

        return self.current_position

    async def write_position(self, position: int) -> int | None:
        """Write a read position to the store and restart the count to the next write.

        Returns:
            The stream position of the written message, or ``None`` when the store
            holds it for the active Unit of Work.
        """
        logger.debug(f"Updating Read Position of {self.subscriber_name} to {position}")

        self.messages_since_last_position_write = 0

        result = await asyncio.to_thread(
            self.event_store._write_message,
            self.subscriber_stream_name,
            "Read",
            {"position": position},
            metadata={
                "headers": {
                    "id": str(uuid4()),
                    "type": "Read",
                    "time": self.engine.domain.clock.now().isoformat(),
                    "stream": self.subscriber_stream_name,
                },
                "domain": {
                    "kind": MessageType.READ_POSITION.value,
                    "origin_stream": self.stream_category,
                },
            },
        )
        # The durable cursor checkpoint advanced to this position (the spec's Flush).
        recovery_trace.record(action="flush", position=position)
        return result

    def filter_on_origin(self, messages: list[Message]) -> list[Message]:
        """Keep the messages whose origin stream category is ``origin_stream``.

        Returns every message when ``origin_stream`` is not set.
        """
        if not self.origin_stream:
            return messages

        filtered_messages = []

        for message in messages:
            origin_stream = (
                message.metadata
                and message.metadata.domain
                and self.event_store.category(
                    message.metadata.domain.origin_stream or ""
                )
            )

            if self.origin_stream == origin_stream:
                filtered_messages.append(message)

        logger.debug(f"Filtered {len(filtered_messages)} out of {len(messages)}")
        return filtered_messages

    @override
    async def tick(self) -> bool:
        """Process one batch, then step the cursor over any abandoned ``$all`` gaps.

        ``process_batch`` carries the present messages forward one at a time. The tick
        then advances ``current_position`` to the gap-safe watermark from
        ``_gap_safe_batch``. The step passes abandoned holes and snapshot positions.
        They carry no message, so ``process_batch`` cannot move past them. The step runs
        *after* ``process_batch``, which keeps the cursor crash-safe. An exception in
        ``process_batch`` skips the step. An interrupted batch leaves the cursor at the
        last message actually processed. The step does nothing for a single-category
        subscription, whose ``_gap_watermark`` stays -1.

        Returns ``True`` when the tick processed messages or moved the cursor.
        """
        messages = await self.get_next_batch_of_messages()
        if messages:
            await self.process_batch(messages)

        advanced = self._gap_watermark > self.current_position
        if advanced:
            await self.update_read_position(self._gap_watermark)

        # Only progress made here resets the idle wait. A read of nothing but
        # snapshot rows has no messages yet moves the cursor, and more rows may
        # follow, so it counts as activity. A failed position waiting for
        # recovery keeps ``poll()`` busy, but reading nothing new is idle.
        backoff = self._synced_backoff()
        if messages or advanced:
            backoff.on_activity()
        else:
            backoff.on_idle()

        return bool(messages) or advanced

    def _read_max_tick_interval(self, es_config: dict[str, Any]) -> float | None:
        """Return the ``max_tick_interval`` setting, or ``None`` when it is unset.

        A value that is not a finite number of 0 or more (a boolean, ``None``,
        nan, infinity or a negative number) logs
        ``subscription.max_tick_interval_invalid`` and counts as unset, so the
        default cap applies.
        """
        if "max_tick_interval" not in es_config:
            return None
        raw = es_config["max_tick_interval"]
        value = math.nan
        # bool is a subclass of int, so float(True) would silently give 1.0.
        if not isinstance(raw, bool):
            with contextlib.suppress(TypeError, ValueError):
                value = float(raw)
        # nan or infinity would remove the cap: min(wait, nan) returns wait.
        if math.isfinite(value) and value >= 0:
            return value
        logger.warning(
            "subscription.max_tick_interval_invalid",
            extra={
                "subscriber": self.subscriber_name,
                "max_tick_interval": raw,
                "default": DEFAULT_MAX_TICK_INTERVAL,
            },
        )
        return None

    def _resolve_max_tick_interval(self, *, warn: bool) -> float:
        """Return the idle-wait cap from ``max_tick_interval`` and ``tick_interval``.

        An unset ``max_tick_interval`` gives ``DEFAULT_MAX_TICK_INTERVAL``, or
        ``tick_interval`` when that is longer. ``0`` gives ``tick_interval``, so
        the wait never grows. A value above 0 and below ``tick_interval`` also
        gives ``tick_interval``, and logs ``subscription.max_tick_interval_ignored``
        when ``warn`` is true.
        """
        base = float(self.tick_interval)
        setting = self._max_tick_interval_setting
        if setting is None:
            return max(DEFAULT_MAX_TICK_INTERVAL, base)
        if 0 < setting < base and warn:
            logger.warning(
                "subscription.max_tick_interval_ignored",
                extra={
                    "subscriber": self.subscriber_name,
                    "tick_interval": base,
                    "max_tick_interval": setting,
                },
            )
        return max(setting, base)

    def _build_backoff(self, *, warn: bool) -> AdaptiveBackoff:
        """Build the idle backoff for the current ``tick_interval``."""
        return AdaptiveBackoff(
            self.tick_interval,
            self._resolve_max_tick_interval(warn=warn),
            start=IDLE_BACKOFF_START,
        )

    def _synced_backoff(self) -> AdaptiveBackoff:
        """Return the idle backoff, rebuilt first if ``tick_interval`` changed.

        ``tick_interval`` is a plain attribute that callers may reassign after
        construction. The backoff must then start from the new value.
        """
        if self._backoff.base != float(self.tick_interval):
            self._backoff = self._build_backoff(warn=False)
        return self._backoff

    @override
    def _next_tick_wait(self) -> float:
        """Wait the idle backoff's current value before the next tick."""
        return self._synced_backoff().current

    @override
    async def get_next_batch_of_messages(self) -> list[Message]:
        """Read up to ``messages_per_tick`` messages after the current position.

        The batch keeps only messages from ``origin_stream`` when it is set. A ``$all``
        batch also stops at a missing ``global_position`` until the gap fills or times
        out.
        """
        if self.stream_category == "$all":
            # ``$all`` spans snapshot streams. The read drops snapshot rows, but
            # each one holds a ``global_position``, so the gap walk must count
            # those positions as present or it would wait at every snapshot.
            messages, snapshot_positions = await asyncio.to_thread(
                self.event_store._read_with_snapshot_positions,
                self.stream_category,
                position=self.current_position + 1,
                limit=self.messages_per_tick,
            )
            messages = self._gap_safe_batch(
                messages, snapshot_positions=snapshot_positions
            )
        else:
            messages = await asyncio.to_thread(
                self.event_store.read,
                self.stream_category,
                position=self.current_position + 1,
                limit=self.messages_per_tick,
            )

        return self.filter_on_origin(messages)

    def _gap_safe_batch(
        self, messages: list[Message], snapshot_positions: Iterable[int] = ()
    ) -> list[Message]:
        """Return the part of a ``$all`` batch that is safe to process now.

        Keeps the contiguous run of ``global_position`` values from
        ``current_position + 1`` and stops at the first missing position. A position
        missing for longer than ``gap_timeout_seconds`` is abandoned and stepped over.
        Messages above an unfilled gap are held. An empty list means hold this tick.
        See ADR-0025 for why a ``$all`` subscription waits at gaps.

        ``snapshot_positions`` are the ``global_position`` values of snapshot rows
        the read skipped. They count as present, so the walk steps over them.

        Sets ``self._gap_watermark`` to the highest settled position, abandoned holes
        and snapshot positions included. ``tick`` advances the cursor to it after
        processing the batch.
        """
        positioned = [
            (m.metadata.event_store.global_position, m)
            for m in messages
            if m.metadata
            and m.metadata.event_store
            and m.metadata.event_store.global_position is not None
        ]
        if len(positioned) < len(messages):
            # The gap walk needs a global_position, so records without one are
            # dropped here rather than in ``process_batch``. Log it so the drop
            # (a sign of a malformed store record) is not silent.
            logger.warning(
                f"[{self.subscriber_class_name}] Skipping "
                f"{len(messages) - len(positioned)} $all record(s) with no "
                f"global_position"
            )
        snapshots = set(snapshot_positions)
        if not positioned and not snapshots:
            # Empty batch, or (defensively) only records missing a position: no
            # frontier to gate, so clear the gap timers and let the downstream
            # corruption guard handle any position-less records.
            self._gap_first_seen.clear()
            self._gap_watermark = self.current_position
            return messages

        now = time.monotonic()
        entry_cursor = self.current_position
        present = {position for position, _ in positioned} | snapshots
        # ``global_position`` starts at 1, so a fresh subscription (current == -1)
        # expects position 1. The clamp keeps the first real position from counting
        # as a gap.
        safe, abandoned = _walk_gap_frontier(
            self, max(self.current_position + 1, 1), present, now
        )

        if checkpoint_trace.is_active():
            # Record this batch's gap-safe advance for the spec-conformance check in
            # specs/Checkpoint.tla. A fresh subscription starts both watermarks at -1.
            # The Checkpoint.tla cursor domain starts at 0, and the converter rejects
            # -1. Both values are clamped to 0, which means the same "before
            # position 1".
            checkpoint_trace.record(
                cursor=max(entry_cursor, 0),
                present=list(present),
                abandoned=abandoned,
                safe=max(safe, 0),
            )

        self._gap_watermark = safe

        return [message for position, message in positioned if position <= safe]

    @override
    async def process_batch(self, messages: list[Message]) -> int:
        """Process a batch of messages in order, advancing the read position past each.

        Each message goes to the engine's ``handle_message``. A message that is not
        asynchronous was already handled inline and is skipped. A message whose
        idempotency key is already recorded as ``success`` is skipped and counted as
        successful.

        When the handler fails and recovery is enabled, a ``Failed`` record is written
        before the read position moves past the message (see ``specs/Recovery.tla``).
        If that write raises, the read position stays where it was and the message is
        read again on the next tick. With ``enable_recovery=False`` a failed message
        is dropped and not retried.

        Args:
            messages: The batch of messages to process.

        Returns:
            The number of messages handled successfully, idempotent skips included.
        """
        successful_count = 0

        # The idempotency store is inactive when Redis is not configured.
        idempotency_store = self.engine.domain.idempotency_store

        for message in messages:
            # Messages read from the event store are always deserialized with
            # metadata (headers + store positions). Guard defensively so a
            # malformed record is skipped rather than crashing the batch.
            if (
                message.metadata is None
                or message.metadata.event_store is None
                or message.metadata.event_store.global_position is None
            ):
                logger.warning(
                    f"[{self.subscriber_class_name}] "
                    f"Skipping message with missing metadata/position"
                )
                continue

            received = _received_message(
                message, message.metadata, message.metadata.event_store.global_position
            )
            skip = await _skip_handled_message(self, received, idempotency_store)
            if skip is _HandledSkip.IDEMPOTENT:
                successful_count += 1
            if skip is not _HandledSkip.NOT_SKIPPED:
                continue

            if await _handle_and_advance(self, received, idempotency_store):
                successful_count += 1

        return successful_count

    async def _record_failed_position(
        self,
        position: int,
        message_type: str,
        message_id: str,
        stream_name: str | None = None,
        stream_position: int | None = None,
    ) -> None:
        """Write a ``Failed`` record so a later recovery pass can retry the message.

        Args:
            position: The global position of the failed message.
            message_type: The type string of the failed message.
            message_id: The ID of the failed message.
            stream_name: The specific stream name (e.g., ``user-123``).
            stream_position: The per-stream position of the message.
        """
        existing = self._failed_positions.get(position, {})
        retry_count = existing.get("retry_count", 0)

        logger.info(
            f"[{self.subscriber_class_name}] Recording failed position {position} "
            f"(retry {retry_count}/{self.max_retries})"
        )

        await asyncio.to_thread(
            self.event_store._write_message,
            self.failed_positions_stream,
            FailedPositionStatus.FAILED.value,
            {
                "position": position,
                "message_type": message_type,
                "message_id": message_id,
                "retry_count": retry_count,
                "stream_name": stream_name,
                "stream_position": stream_position,
            },
            metadata={
                "headers": {
                    "id": str(uuid4()),
                    "type": FailedPositionStatus.FAILED.value,
                    "time": self.engine.domain.clock.now().isoformat(),
                    "stream": self.failed_positions_stream,
                },
                "domain": {
                    "kind": MessageType.READ_POSITION.value,
                    "origin_stream": self.stream_category,
                },
            },
        )

        # Trace the spec's Record step now that the Failed record is durable.
        # Recording the same position twice leaves the recorded set unchanged.
        recovery_trace.record(action="record", position=position)

        # Update in-memory tracking only after the record is durable. A raised write
        # above then leaves no stale entry. A later recovery pass never acts on a
        # position that was never recorded.
        self._failed_positions[position] = {
            "retry_count": retry_count,
            "stream_name": stream_name,
            "stream_position": stream_position,
        }

    async def _write_recovery_status(
        self,
        position: int,
        status: FailedPositionStatus,
        retry_count: int,
        message_type: str = "unknown",
        message_id: str = "unknown",
        stream_name: str | None = None,
        stream_position: int | None = None,
    ) -> None:
        """Append a ``Resolved``, ``Exhausted`` or ``Purged`` record for a position.

        Writes through ``write_recovery_status_record`` on a worker thread.

        Args:
            position: The global position of the message.
            status: The recovery status to record.
            retry_count: The current retry count.
            message_type: The type string of the message.
            message_id: The ID of the message.
            stream_name: The specific stream name (e.g., ``user-123``). With
                ``stream_position`` it lets ``protean eventstore dlq inspect`` re-read
                the event.
            stream_position: The per-stream position of the message.
        """
        await asyncio.to_thread(
            write_recovery_status_record,
            self.event_store,
            self.failed_positions_stream,
            self.stream_category,
            self.engine.domain.clock.now().isoformat(),
            position,
            status,
            retry_count=retry_count,
            message_type=message_type,
            message_id=message_id,
            stream_name=stream_name,
            stream_position=stream_position,
        )

    async def _rebuild_retry_counts(self) -> None:
        """Rebuild the in-memory failed positions cache from the failed-positions stream.

        Uses a checkpoint to avoid re-reading the entire failed-positions stream
        on every restart. The checkpoint stores the per-stream position of the
        last record processed and a snapshot of unresolved positions at that
        point. On rebuild, only records written after the checkpoint are read
        and merged into the restored snapshot.

        When no checkpoint exists (first run), the entire stream is read from
        position 0. After processing, a new checkpoint is written so that
        subsequent rebuilds start from where this one left off.
        """
        # Reconstruct the unresolved set the same way ``protean recover`` reads
        # it, so the CLI reports and clears exactly what this rebuild would chase.
        (
            self._failed_positions,
            new_watermark,
            records_read,
        ) = await asyncio.to_thread(
            reconstruct_unresolved,
            self.event_store,
            self.recovery_checkpoint_stream,
            self.failed_positions_stream,
        )

        # Surface a restore that left the checkpoint ahead of the failed stream.
        # The best-effort reconstruction above starts at the stale watermark, so a
        # failure appended after the restore at a reused position below it is not
        # read, and recovery tracking is then incomplete. The state cannot be
        # reconciled reliably (the failed stream reuses positions after the
        # truncation and the snapshot has no resolved-position tombstones), so warn
        # and keep running instead of failing startup: refusing would strand the
        # operator, since ``protean recover`` reports this state ``unknown`` and
        # its reset refuses an unknown finding.
        if await asyncio.to_thread(
            checkpoint_ahead_of_failed_stream,
            self.event_store,
            self.recovery_checkpoint_stream,
            self.failed_positions_stream,
        ):
            logger.warning(
                f"[{self.subscriber_class_name}] Recovery checkpoint is ahead of "
                f"its failed-positions stream (a restore left it inconsistent); "
                f"recovery tracking may be incomplete. Run 'protean recover "
                f"--verify-checkpoints' to inspect."
            )

        # Write a fresh checkpoint only when new records were merged, so the next
        # rebuild resumes past them instead of re-reading the whole failed stream.
        if records_read:
            await self._write_recovery_checkpoint(new_watermark)

        if self._failed_positions:
            logger.info(
                f"[{self.subscriber_class_name}] Rebuilt retry counts: "
                f"{len(self._failed_positions)} failed position(s) pending recovery"
            )

    async def _write_recovery_checkpoint(self, watermark: int) -> None:
        """Write a recovery checkpoint with the current watermark and unresolved positions.

        Each checkpoint is a new record in the append-only checkpoint stream. Startup
        reads only the last record, via ``get_last_stream_message``. Earlier records
        do no harm. On the ``sql`` event store, an unscoped ``protean eventstore
        prune`` deletes the earlier records that every ``$all`` subscription has read.

        Args:
            watermark: The per-stream position to start reading from on next rebuild.
        """
        await asyncio.to_thread(
            write_recovery_checkpoint_record,
            self.event_store,
            self.recovery_checkpoint_stream,
            self.stream_category,
            self.engine.domain.clock.now().isoformat(),
            watermark,
            self._failed_positions,
        )

    def _get_unresolved_positions(self) -> dict[int, dict[str, Any]]:
        return dict(self._failed_positions)

    async def run_recovery_pass(self) -> int:
        """Retry the handler on each unresolved failed position.

        For each position, the pass re-reads the original message from the event
        store by its stream name and retries the handler. On success the pass writes
        a ``Resolved`` record. For a position past ``max_retries`` it writes an
        ``Exhausted`` record.

        Returns:
            The number of positions recovered successfully.
        """
        unresolved = self._get_unresolved_positions()
        if not unresolved:
            return 0

        logger.info(
            f"[{self.subscriber_class_name}] Recovery pass: "
            f"{len(unresolved)} position(s) to retry"
        )

        recovered_count = 0

        for position, info in unresolved.items():
            if self._quiescing():
                # Each position below awaits a store read and a handler
                # dispatch, so a drain can land part way through the pass.
                # A recovery item is fresh intake, so stop after the item in
                # flight instead of working through the rest of the snapshot.
                # The positions left over stay unresolved and are picked up by
                # the next pass, here or in the replacement process.
                logger.info(
                    f"[{self.subscriber_class_name}] Recovery pass stopped: "
                    f"engine is draining or shutting down"
                )
                break

            if await _recover_position(self, position, info):
                recovered_count += 1

        return recovered_count

    async def replay_exhausted(
        self,
        event: Message,
        position: int,
        *,
        message_type: str,
        message_id: str,
        stream_name: str | None,
        stream_position: int | None,
        retry_count: int,
    ) -> ReplayOutcome:
        """Dispatch one exhausted position to the handler again and record the outcome.

        ``event`` is the message already re-read from the store. The handler runs once.
        On success a ``Resolved`` record is written, so the position is no longer
        listed as exhausted. On failure a fresh ``Failed`` record is written, so the
        position reopens and is tracked again on the next rebuild. A server that is
        already running picks it up when it next starts.

        The read cursor does not move. The handler's side effects run again.

        A command whose deadline has passed is not dispatched and nothing is written,
        so the position stays ``Exhausted`` for the operator to purge. The deadline is
        checked against the engine domain's clock. ``handle_message`` checks it again a
        moment later, so a deadline that falls between the two checks is skipped by
        the engine and still recorded ``Resolved``.

        Returns:
            ``ReplayOutcome.RESOLVED`` when the handler succeeded,
            ``ReplayOutcome.REOPENED`` when it failed again, and
            ``ReplayOutcome.EXPIRED`` when the command had expired and was not
            dispatched.
        """
        headers = event.metadata.headers if event.metadata else None
        # The engine skips an expired command but reports it handled, so
        # dispatching it would record ``Resolved`` for a handler that never ran.
        # A ``Failed`` record would hand it to the recovery pass, which goes
        # through the same engine path, so nothing is written.
        if headers and headers.is_expired(now=self.engine.domain.clock.now()):
            return ReplayOutcome.EXPIRED

        # ``current_position`` is left alone: rewinding the shared ``position-*``
        # stream would reprocess every event since the failure.
        is_successful = await self.engine.handle_message(
            self.handler, event, worker_id=self.subscription_id
        )

        if is_successful:
            await self._write_recovery_status(
                position,
                FailedPositionStatus.RESOLVED,
                retry_count,
                message_type=message_type,
                message_id=message_id,
                stream_name=stream_name,
                stream_position=stream_position,
            )
        else:
            # Reopen with a fresh ``Failed`` record. This out-of-band
            # subscription never rebuilt its cache, so ``_failed_positions`` is
            # empty and the record's ``retry_count`` resets to 0: the recovery
            # pass then gets a full retry budget on the reopened position.
            await self._record_failed_position(
                position,
                message_type,
                message_id,
                stream_name=stream_name,
                stream_position=stream_position,
            )

        return ReplayOutcome.RESOLVED if is_successful else ReplayOutcome.REOPENED

    async def maybe_run_recovery(self) -> int:
        """Run a recovery pass at most once per ``recovery_interval_seconds``.

        Returns:
            The number of positions recovered, or 0 if recovery was skipped.
        """
        if not self.enable_recovery:
            return 0

        now = time.monotonic()
        if now - self._last_recovery_time < self.recovery_interval_seconds:
            return 0

        self._last_recovery_time = now
        return await self.run_recovery_pass()

    @override
    async def poll(self) -> None:
        """Run the poll loop, with a periodic recovery pass for failed positions."""
        consecutive_errors = 0

        while self.keep_going and not self._quiescing():
            try:
                with self.engine.domain.domain_context():
                    started = time.monotonic()
                    with self._batch_in_flight():
                        had_work = await self.tick()

                        # Periodically attempt recovery of failed positions.
                        # A recovery pass re-reads failed positions and
                        # dispatches handlers, so it is fresh intake, not
                        # in-flight work: skip it if a drain began while the
                        # tick above was running, rather than fanning out new
                        # handlers after the trigger. A recovered position
                        # dispatched its handler, which may have raised
                        # messages for other subscriptions.
                        if not self._quiescing() and await self.maybe_run_recovery():
                            had_work = True
                    # A failed position waiting for its next retry is work
                    # still to do, whether or not this pass recovered any.
                    if self.enable_recovery and self._failed_positions:
                        had_work = True
                    self._record_tick(started, had_work)
                    consecutive_errors = 0
                    await self._pause_between_ticks()

            except asyncio.CancelledError:
                logger.info(f"Subscription cancelled: {self.subscriber_name}")
                break

            except Exception:  # Keep the subscription alive: log, then back off.
                self._forget_idle_tick()
                consecutive_errors += 1
                logger.exception(
                    f"Error in subscription {self.subscriber_name} "
                    f"(attempt {consecutive_errors})"
                )
                backoff = min(2 ** (consecutive_errors - 1), 30)
                await asyncio.sleep(backoff)

    @override
    async def cleanup(self) -> None:
        """Write the current read position to the store during shutdown."""
        await self.update_current_position_to_store()


class _HandledSkip(Enum):
    """Whether ``process_batch`` skipped a message it did not need to handle."""

    NOT_SKIPPED = "not_skipped"
    # Not asynchronous: already handled inline, not counted as successful.
    INLINE = "inline"
    # Idempotency key already recorded as a success: counted as successful.
    IDEMPOTENT = "idempotent"


class _ReceivedMessage(NamedTuple):
    """A message from the batch with the fields ``process_batch`` logs and checks."""

    message: Message
    metadata: Metadata
    position: int
    message_type: str
    message_id: str
    short_id: str
    idempotency_key: str | None


def _received_message(
    message: Message, metadata: Metadata, position: int
) -> _ReceivedMessage:
    """Read the fields ``process_batch`` needs from a message, once."""
    message_id = metadata.headers.id or "unknown"
    return _ReceivedMessage(
        message=message,
        metadata=metadata,
        position=position,
        message_type=metadata.headers.type or "unknown",
        message_id=message_id,
        short_id=message_id[:8],
        idempotency_key=metadata.headers.idempotency_key if metadata.headers else None,
    )


async def _skip_handled_message(
    subscription: EventStoreSubscription,
    received: _ReceivedMessage,
    idempotency_store: Any,
) -> _HandledSkip:
    """Log the message, and advance past it when it needs no handling.

    A message that is not asynchronous, or whose idempotency key is already
    recorded as ``success``, gets a ``handle_ok`` trace record and a cursor
    write, in that order.
    """
    metadata, position = received.metadata, received.position

    # Log the message being picked up, with payload
    logger.info(
        f"[{subscription.subscriber_class_name}] "
        f"Received {received.message_type} (ID: {received.short_id}..., pos: {position})\n"
        f"  Payload: {received.message.to_dict()}"
    )

    if not (metadata.domain and metadata.domain.asynchronous):
        logger.info(
            f"[{subscription.subscriber_class_name}] "
            f"{received.message_type} (pos: {position}): already processed inline"
        )
        # A skipped sync message is a non-failed advance past the cursor,
        # the same transition the spec models as HandleOk. Emit before the
        # cursor write so a durable flush lands after it in the log.
        recovery_trace.record(action="handle_ok", position=position)
        await subscription.update_read_position(position)
        return _HandledSkip.INLINE

    # Only ``success`` means the command was handled. An ``accepted`` key
    # belongs to a command that waits for this handler.
    if received.idempotency_key and idempotency_store.is_active:
        existing = idempotency_store.check(received.idempotency_key)
        if existing and existing.get("status") == SUCCESS:
            logger.info(
                f"[{subscription.subscriber_class_name}] "
                f"{received.message_type} (ID: {received.short_id}...): "
                f"already processed (idempotent)"
            )
            # An idempotent skip is a non-failed advance (already handled),
            # the same HandleOk transition the spec models. Emit before the
            # cursor write so a durable flush lands after it in the log.
            recovery_trace.record(action="handle_ok", position=position)
            await subscription.update_read_position(position)
            return _HandledSkip.IDEMPOTENT

    return _HandledSkip.NOT_SKIPPED


async def _handle_and_advance(
    subscription: EventStoreSubscription,
    received: _ReceivedMessage,
    idempotency_store: Any,
) -> bool:
    """Hand the message to the engine, then advance the cursor past it.

    Returns whether the engine handled the message successfully.
    """
    position = received.position

    is_successful = await subscription.engine.handle_message(
        subscription.handler, received.message, worker_id=subscription.subscription_id
    )

    if not is_successful:
        await _record_handler_failure(subscription, received)

    # Trace the in-memory cursor advance: HandleOk for a handled message, Advance
    # for a failed one after its record when recovery is enabled. ``write_position``
    # traces the durable flush, and that entry must come after this advance. The
    # spec's Flush step requires the durable cursor (cursorDur) to be below the
    # in-memory cursor (cursorMem).
    recovery_trace.record(
        action="handle_ok" if is_successful else "advance", position=position
    )

    # Advance the cursor after any failure record (non-blocking, to avoid a
    # poison pill). With recovery enabled the record above is already
    # durable. With recovery disabled, the subscription drops a failed message by
    # design.
    await subscription.update_read_position(position)

    if is_successful:
        logger.info(
            f"[{subscription.subscriber_class_name}] "
            f"Completed {received.message_type} (ID: {received.short_id}..., pos: {position})"
        )
        _record_handled(idempotency_store, received.message)

    return is_successful


def _record_handled(idempotency_store: Any, message: Message) -> None:
    """Record the message's idempotency key as ``success`` once the engine handled it.

    The result stays what an ``accepted`` entry holds, which is what
    ``domain.process()`` returned, so a repeat submission gets the same answer.
    With no entry, the result is the message's stream position. An existing
    ``success`` entry stays as it is.
    """
    metadata = message.metadata
    headers = metadata.headers if metadata else None
    key = headers.idempotency_key if headers else None
    if metadata is None or not key or not idempotency_store.is_active:
        return
    existing = idempotency_store.check(key)
    if existing and existing.get("status") == SUCCESS:
        return
    if existing and existing.get("status") == ACCEPTED:
        result = existing.get("result")
    else:
        result = metadata.event_store.position if metadata.event_store else None
    idempotency_store.record_success(key, result)


async def _record_handler_failure(
    subscription: EventStoreSubscription, received: _ReceivedMessage
) -> None:
    """Log a failed message and, with recovery enabled, write its ``Failed`` record."""
    metadata, position = received.metadata, received.position
    logger.warning(
        f"[{subscription.subscriber_class_name}] "
        f"Failed {received.message_type} (ID: {received.short_id}..., pos: {position})"
    )
    recovery_trace.record(action="fail", position=position)
    # Record the failure durably BEFORE advancing the cursor past it
    # (see specs/Recovery.tla): the recovery record has to be durable
    # first, or a crash in the gap would drop the message.
    if not subscription.enable_recovery:
        return
    stream_name = metadata.headers.stream if metadata.headers else None
    stream_position = metadata.event_store.position if metadata.event_store else None
    await subscription._record_failed_position(
        position,
        received.message_type,
        received.message_id,
        stream_name=stream_name,
        stream_position=stream_position,
    )


def _walk_gap_frontier(
    subscription: EventStoreSubscription, expected: int, present: set[int], now: float
) -> tuple[int, list[int]]:
    """Find the safe watermark by checking each position from ``expected`` upward.

    A missing position younger than ``gap_timeout_seconds`` stops the walk. An older
    one is abandoned and stepped over.

    Returns:
        The highest settled position (``current_position`` when none settles),
        and the holes abandoned on the way, in ascending order.
    """
    highest = max(present)
    abandoned: list[int] = []  # holes stepped over this batch (Checkpoint trace)
    safe = subscription.current_position
    while expected <= highest:
        if expected in present:
            subscription._gap_first_seen.pop(expected, None)
            safe = expected
        else:
            first_seen = subscription._gap_first_seen.setdefault(expected, now)
            if now - first_seen < subscription.gap_timeout_seconds:
                break  # Hold until the gap fills.
            logger.warning(
                f"[{subscription.subscriber_class_name}] Abandoning gap at "
                f"global_position {expected} after "
                f"{subscription.gap_timeout_seconds}s (assumed rolled back)"
            )
            subscription._gap_first_seen.pop(expected, None)
            abandoned.append(expected)
            safe = expected
        expected += 1
    return safe, abandoned


async def _recover_position(
    subscription: EventStoreSubscription, position: int, info: dict[str, Any]
) -> bool:
    """Retry one failed position, or mark it ``Exhausted`` past ``max_retries``.

    Returns whether the retry resolved the position.
    """
    new_retry_count = info.get("retry_count", 0) + 1

    if new_retry_count > subscription.max_retries:
        await _exhaust_position(subscription, position, info, new_retry_count)
        return False

    # Re-read the original message from the event store, using the record's
    # specific stream/position when present and otherwise the category
    # stream. ``protean recover`` reads through the same helper, so it
    # flags exactly the positions this re-read cannot find.
    messages = await asyncio.to_thread(
        read_recovery_message,
        subscription.event_store,
        subscription.stream_category,
        position,
        info,
    )

    if not messages:
        logger.warning(
            f"[{subscription.subscriber_class_name}] Could not find message at "
            f"position {position} for recovery"
        )
        return False

    return await _retry_recovered_message(
        subscription, position, info, new_retry_count, messages[0]
    )


async def _exhaust_position(
    subscription: EventStoreSubscription,
    position: int,
    info: dict[str, Any],
    new_retry_count: int,
) -> None:
    """Write an ``Exhausted`` record for a position and stop tracking it."""
    logger.warning(
        f"[{subscription.subscriber_class_name}] Position {position} exhausted "
        f"after {subscription.max_retries} retries"
    )
    await subscription._write_recovery_status(
        position,
        FailedPositionStatus.EXHAUSTED,
        new_retry_count,
        stream_name=info.get("stream_name"),
        stream_position=info.get("stream_position"),
    )
    subscription._failed_positions.pop(position, None)

    # The recovery pass made this position terminal without delivering it. The
    # spec models this as Recover with delivered = FALSE.
    recovery_trace.record(action="recover", position=position, delivered=False)

    subscription.engine.emitter.emit(
        event="handler.failed",
        stream=subscription.stream_category,
        message_id=f"pos-{position}",
        message_type="recovery",
        status="exhausted",
        handler=subscription.subscriber_class_name,
        error=f"Exhausted after {subscription.max_retries} retries",
        worker_id=subscription.subscription_id,
    )


async def _retry_recovered_message(
    subscription: EventStoreSubscription,
    position: int,
    info: dict[str, Any],
    new_retry_count: int,
    message: Message,
) -> bool:
    """Hand a re-read message to the engine and record the outcome.

    On success it writes a ``Resolved`` record. On failure it writes a fresh
    ``Failed`` record with the new retry count. Returns whether it succeeded.
    """
    stream_name = info.get("stream_name")
    stream_position = info.get("stream_position")

    # A re-read message always carries metadata, but the type allows None, so the
    # type and id fall back to "unknown".
    headers = message.metadata.headers if message.metadata else None
    recovered_message_type = (headers.type if headers else None) or "unknown"
    recovered_message_id = (headers.id if headers else None) or "unknown"

    if subscription.retry_delay_seconds > 0:
        await asyncio.sleep(subscription.retry_delay_seconds)

    logger.info(
        f"[{subscription.subscriber_class_name}] Retrying position {position} "
        f"(attempt {new_retry_count}/{subscription.max_retries})"
    )

    is_successful = await subscription.engine.handle_message(
        subscription.handler, message, worker_id=subscription.subscription_id
    )

    if is_successful:
        logger.info(
            f"[{subscription.subscriber_class_name}] Recovered position {position}"
        )
        _record_handled(subscription.engine.domain.idempotency_store, message)
        await subscription._write_recovery_status(
            position,
            FailedPositionStatus.RESOLVED,
            new_retry_count,
            message_type=recovered_message_type,
            message_id=recovered_message_id,
            stream_name=stream_name,
            stream_position=stream_position,
        )
        subscription._failed_positions.pop(position, None)

        # The recovery pass delivered and resolved this position. The spec models
        # this as Recover with delivered = TRUE.
        recovery_trace.record(action="recover", position=position, delivered=True)
        return True

    logger.warning(
        f"[{subscription.subscriber_class_name}] Position {position} still failing "
        f"(attempt {new_retry_count}/{subscription.max_retries})"
    )
    subscription._failed_positions[position] = {
        "retry_count": new_retry_count,
        "stream_name": stream_name,
        "stream_position": stream_position,
    }
    await subscription._record_failed_position(
        position,
        recovered_message_type,
        recovered_message_id,
        stream_name=stream_name,
        stream_position=stream_position,
    )
    return False
