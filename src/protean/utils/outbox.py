"""Model, query and repair the outbox that holds messages for broker delivery."""

import logging
import math
import random
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime, timedelta
from enum import Enum
from functools import partial
from typing import TYPE_CHECKING, Annotated, Any, cast

from pydantic import BeforeValidator, Field

if TYPE_CHECKING:
    from protean.core.event import BaseEvent
    from protean.core.queryset import QuerySet

from protean.core.aggregate import BaseAggregate
from protean.core.index import Index
from protean.core.repository import BaseRepository
from protean.exceptions import (
    ConfigurationError,
    DeserializationError,
    ValidationError,
)
from protean.fields import Auto, field
from protean.infra.dao import _earlier_than
from protean.port.dao import HoldBack
from protean.utils import (
    DomainObjects,
    OptionalStdlibDatetime,
    StdlibDatetime,
    ensure_utc_aware,
    fqn,
    outbox_trace,
)
from protean.utils.eventing import Metadata
from protean.utils.globals import _domain_now
from protean.utils.query import F, Q

logger = logging.getLogger(__name__)

PAGE_SIZE = 50
DEFAULT_LOCK_DURATION_MINUTES = 5

# Fallback broker name for an outbox row whose target broker is unspecified.
# Matches the UnitOfWork default (``outbox_config.get("broker", "default")``).
DEFAULT_TARGET_BROKER = "default"

# ADR-0028 decision 3 reserves this stream suffix, so a partition key can never
# equal it. ``backfill`` is configurable through ``[server.priority_lanes]``.
# ``dlq`` is fixed, so the module holds it as a constant.
RESERVED_DLQ_TOKEN = "dlq"

# Matches the ``Outbox.partition_key`` field ceiling. The key check rejects an
# over-long key with a clear reason before ``create_message`` reaches the
# generic ``MaxLengthValidator``.
MAX_PARTITION_KEY_LENGTH = 255


def invalid_partition_key_reason(
    partition_key: str | None, backfill_suffix: str
) -> str | None:
    """Return why *partition_key* cannot be used for partition routing, or ``None``.

    ADR-0028 sets these rules. A key is rejected when it:

    - is empty,
    - is longer than ``MAX_PARTITION_KEY_LENGTH``,
    - contains a colon,
    - equals ``"dlq"`` or *backfill_suffix*, or
    - has the ``__name__`` form.

    Args:
        partition_key: ``None`` counts as an empty key.
        backfill_suffix: The configured ``[server.priority_lanes]``
            ``backfill_suffix``.
    """
    if not partition_key:
        return "partition key is null or empty"
    if len(partition_key) > MAX_PARTITION_KEY_LENGTH:
        return (
            f"partition key exceeds {MAX_PARTITION_KEY_LENGTH} characters "
            f"(got {len(partition_key)})"
        )
    if ":" in partition_key:
        return "partition key contains a colon"
    if partition_key in (RESERVED_DLQ_TOKEN, backfill_suffix):
        return f"partition key '{partition_key}' is a reserved lane/DLQ token"
    if (
        len(partition_key) >= 4
        and partition_key.startswith("__")
        and partition_key.endswith("__")
    ):
        return (
            f"partition key '{partition_key}' uses the reserved "
            "'__name__' sentinel form"
        )
    return None


def _coerce_target_broker(value: Any) -> Any:
    """Coerce a NULL ``target_broker`` to the default broker name.

    The column is NOT NULL, but outbox rows written before the field was
    populated may hold NULL. Coercing on read lets those legacy rows load
    while keeping the (message_id, target_broker) unique guarantee intact for
    new rows.
    """
    return DEFAULT_TARGET_BROKER if value is None else value


# Each numeric ``[outbox.retry]`` key, with its lowest and highest value.
_RETRY_NUMBER_RANGES: dict[str, tuple[float, float]] = {
    "base_delay_seconds": (0, math.inf),
    "max_backoff_seconds": (0, math.inf),
    "backoff_multiplier": (1, math.inf),
    "jitter_factor": (0, 1),
}


def _checked_max_attempts(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigurationError(
            f"outbox.retry.max_attempts must be a whole number of at least 1, "
            f"got {value!r}"
        )
    return value


def _checked_jitter(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ConfigurationError(
            f"outbox.retry.jitter must be true or false, got {value!r}"
        )
    return value


def _is_finite(value: float) -> bool:
    # ``math.isfinite`` converts an int to a float and raises
    # ``OverflowError`` for an int too large for a float.
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _checked_retry_number(key: str, value: Any) -> float:
    low, high = _RETRY_NUMBER_RANGES[key]
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not _is_finite(value)
        or not low <= value <= high
    ):
        limits = f"of at least {low}" if high == math.inf else f"from {low} to {high}"
        raise ConfigurationError(
            f"outbox.retry.{key} must be a finite number {limits}, got {value!r}"
        )
    return value


_RETRY_CHECKS: dict[str, Callable[[Any], Any]] = {
    "max_attempts": _checked_max_attempts,
    "jitter": _checked_jitter,
    **{key: partial(_checked_retry_number, key) for key in _RETRY_NUMBER_RANGES},
}

# The jitter source of a policy built without its own ``rng``.
_JITTER_RNG = random.Random()


@dataclass(frozen=True)
class RetryPolicy:
    """The retry settings for a failed publish, from ``[outbox.retry]``.

    The defaults match the domain config defaults. ``rng`` supplies the
    jitter. Pass a seeded ``random.Random`` for a repeatable schedule.
    """

    max_attempts: int = 3
    base_delay_seconds: float = 1
    max_backoff_seconds: float = 60
    backoff_multiplier: float = 2
    jitter: bool = True
    jitter_factor: float = 0.25
    rng: random.Random = dataclass_field(default=_JITTER_RNG, compare=False, repr=False)

    @classmethod
    def from_config(cls, retry_config: dict[str, Any]) -> "RetryPolicy":
        """Build a policy from an ``[outbox.retry]`` table.

        A missing key takes the class default.

        Raises:
            ConfigurationError: A key is not a retry setting, or holds a value
                of the wrong type or out of its range: ``max_attempts`` must be
                a whole number of at least 1, ``backoff_multiplier`` a number
                of at least 1, ``jitter_factor`` a number from 0 to 1, each
                delay a finite number of at least 0, and ``jitter`` a boolean.
        """
        unknown = sorted(set(retry_config) - set(_RETRY_CHECKS))
        if unknown:
            raise ConfigurationError(
                f"outbox.retry has unknown keys {unknown}. "
                f"Known keys: {sorted(_RETRY_CHECKS)}"
            )
        return cls(**{key: _RETRY_CHECKS[key](v) for key, v in retry_config.items()})

    def delay_seconds(self, failure_count: int) -> float:
        """Return the wait before the retry that follows failure ``failure_count``.

        The first failure waits ``base_delay_seconds``. Each later failure
        multiplies the wait by ``backoff_multiplier``, up to
        ``max_backoff_seconds``. With ``jitter`` on, the wait is scaled by a
        random factor between ``1 - jitter_factor`` and ``1 + jitter_factor``.
        The result never exceeds ``max_backoff_seconds``.
        """
        exponent = max(failure_count - 1, 0)
        try:
            # A float power keeps a large exponent cheap, where an int power
            # would build a huge integer only for ``min`` to drop it.
            delay = self.base_delay_seconds * float(self.backoff_multiplier) ** exponent
        except OverflowError:
            delay = self._overflowed_delay(exponent)
        delay = min(delay, self.max_backoff_seconds)
        if self.jitter:
            delay *= 1 + self.rng.uniform(-self.jitter_factor, self.jitter_factor)
            if delay > self.max_backoff_seconds:
                # Clamping would put every upward draw at the cap, so the
                # retries of capped rows would land together. Reflecting the
                # excess below the cap keeps them spread.
                delay = 2 * self.max_backoff_seconds - delay
        return delay

    def _overflowed_delay(self, exponent: int) -> float:
        """Return the capped wait when ``backoff_multiplier ** exponent`` overflows."""
        # A tiny base delay can bring the product back under the cap, so the
        # product is compared in log space.
        if self.base_delay_seconds == 0 or self.max_backoff_seconds == 0:
            return 0.0
        log_delay = math.log(self.base_delay_seconds) + exponent * math.log(
            self.backoff_multiplier
        )
        if log_delay >= math.log(self.max_backoff_seconds):
            return self.max_backoff_seconds
        return math.exp(log_delay)


class OutboxStatus(Enum):
    """Lifecycle state of an outbox row."""

    PENDING = "pending"
    PROCESSING = "processing"  # To prevent concurrent processing
    PUBLISHED = "published"
    FAILED = "failed"
    ABANDONED = "abandoned"  # Max retries exceeded
    DISCARDED = "discarded"  # Skipped by an operator, kept for audit


class ProcessingResult(Enum):
    """Outcome of :meth:`Outbox.start_processing`."""

    SUCCESS = "success"
    NOT_ELIGIBLE = "not_eligible"
    ALREADY_LOCKED = "already_locked"
    MAX_RETRIES_EXCEEDED = "max_retries_exceeded"
    RETRY_NOT_DUE = "retry_not_due"


class Outbox(BaseAggregate):
    """Outbox is a collection of messages that are to be sent to the event store."""

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    id = Auto(identifier=True)

    # String fields declare ``max_length`` so SQL providers emit ``VARCHAR(N)``
    # instead of ``TEXT`` / ``VARCHAR(MAX)``. Unbounded columns cannot be
    # indexed on SQL Server, require blind prefix lengths on MySQL, and waste
    # storage everywhere. The outbox path needs indexes on exactly these
    # columns. ``data`` stays an unbounded JSON column. SQL providers store
    # ``metadata_`` as a pickled blob, in one column.
    #
    # ``message_id`` holds a composite Protean message id (headers.id) such as
    # ``testdomain::order-<aggregate-id>-3``. It is longer than a bare UUID, so it
    # needs the same 255 ceiling as ``stream_name``. ``causation_id`` holds a
    # parent message id. ``correlation_id`` holds a tracing string that the
    # caller often supplies. Both get the same ceiling.
    message_id: Annotated[str, Field(max_length=255)]
    stream_name: Annotated[str, Field(max_length=255)]
    type: Annotated[str, Field(max_length=255)]
    # An event with no fields writes ``{}``.
    data: dict[str, Any] = field(min_length=0)
    metadata_: Annotated[Metadata, Field(json_schema_extra={"_stored_whole": True})]
    # The creation timestamp takes real UTC and not the injectable clock. A
    # default_factory runs at field-definition time with no ``now`` argument and
    # no reliable domain context. The timestamp belongs to aggregate identity. No
    # deadline or lock boundary depends on it.
    created_at: StdlibDatetime = Field(default_factory=lambda: datetime.now(UTC))
    published_at: OptionalStdlibDatetime = None
    retry_count: int = 0

    last_processed_at: OptionalStdlibDatetime = None
    last_error: dict[str, Any] | None = None

    status: Annotated[str, Field(max_length=32)] = OutboxStatus.PENDING.value

    max_retries: int = 3

    next_retry_at: OptionalStdlibDatetime = None

    # The lock stops a second worker from processing the row.
    locked_until: OptionalStdlibDatetime = None
    locked_by: Annotated[str | None, Field(max_length=128)] = None

    # The event's position within its Unit of Work commit (0, 1, 2, ...),
    # written by the Unit of Work. Breaks ties on ``created_at`` so rows of one
    # commit claim in event order. ``None`` on rows written before it was set.
    sequence_number: int | None = None

    correlation_id: Annotated[str | None, Field(max_length=255)] = None
    causation_id: Annotated[str | None, Field(max_length=255)] = None

    # Partition key for per-key sequential routing (ADR-0028). For a handler
    # category that declares ``sequential_by``, the row takes the key from the
    # event payload at creation. It is ``None`` for a category without
    # partitions. The outbox processor routes a row with a key to
    # ``{stream_category}:{key}`` when the target broker advertises
    # ``STREAM_PARTITIONING``. The Unit of Work validates the key before it stores
    # the row. A row written through the framework therefore never carries a
    # colon or a reserved token. The outbox processor checks a directly
    # constructed row (tests, legacy data) again at publish and abandons it when
    # its key is invalid.
    partition_key: Annotated[str | None, Field(max_length=MAX_PARTITION_KEY_LENGTH)] = (
        None
    )

    # The stream category the row publishes to, copied from
    # ``metadata.domain.stream_category`` when the row is written. The claim
    # groups partitioned rows by it, so a key's later rows wait for its earlier
    # ones (ADR-0028). It is ``None`` on rows written before it was set. Such a
    # row is claimed as if it had no partition key.
    stream_category: Annotated[str | None, Field(max_length=255)] = None

    priority: int = 0  # A higher value is claimed first.

    # The framework writes the internal or an external broker name on every row.
    # The composite (message_id, target_broker) unique index depends on a
    # non-NULL value, so the column is NOT NULL. Rows written before the field was
    # populated can hold NULL. ``_coerce_target_broker`` turns a NULL into the
    # default broker name on read. The field is required and must not be given a
    # default.
    target_broker: Annotated[
        str, BeforeValidator(_coerce_target_broker), Field(max_length=128)
    ]

    @classmethod
    def create_message(
        cls,
        message_id: str,
        stream_name: str,
        message_type: str,
        data: dict[str, Any],
        metadata: Metadata,
        priority: int = 0,
        correlation_id: str | None = None,
        causation_id: str | None = None,
        max_retries: int = 3,
        sequence_number: int | None = None,
        target_broker: str = DEFAULT_TARGET_BROKER,
        partition_key: str | None = None,
        stream_category: str | None = None,
    ) -> "Outbox":
        """Return a new outbox message in ``PENDING`` status.

        Args:
            message_id: The message's ``headers.id``.
            stream_name: The stream the message was written to.
            message_type: The message's ``headers.type``.
            data: The message payload.
            metadata: The message's metadata, which the row keeps as ``metadata_``.
            priority: Higher values are processed first.
            correlation_id: The tracing id shared by related messages.
            causation_id: The ``headers.id`` of the message that caused this one.
            max_retries: The number of failed attempts after which the row is
                abandoned.
            sequence_number: The message's position within its commit. Orders rows
                that share ``priority`` and ``created_at``.
            target_broker: The broker the row is published to. Defaults to
                ``"default"``, whatever the configured internal broker is.
            partition_key: The key that routes the row to its partition
                (ADR-0028), or ``None`` for a category without one. The caller
                checks it with ``invalid_partition_key_reason`` first.
            stream_category: The message's ``metadata.domain.stream_category``.
                ``claim_batch`` groups partitioned rows by it.
        """
        return cls(
            message_id=message_id,
            stream_name=stream_name,
            type=message_type,
            data=data,
            metadata_=metadata,
            priority=priority,
            correlation_id=correlation_id,
            causation_id=causation_id,
            max_retries=max_retries,
            sequence_number=sequence_number,
            target_broker=target_broker,
            partition_key=partition_key,
            stream_category=stream_category,
            status=OutboxStatus.PENDING.value,
        )

    def start_processing(
        self,
        worker_id: str,
        lock_duration_minutes: int = 5,
        now: datetime | None = None,
    ) -> tuple[bool, ProcessingResult]:
        """Lock the row for *worker_id* and set it to ``PROCESSING``, when eligible.

        Args:
            worker_id: The worker that takes the lock.
            lock_duration_minutes: Minutes until the lock expires.
            now: Reference time for the lock/retry comparisons. Defaults to the
                active domain's clock (or real UTC with no context). The method
                reads the clock once and uses that reading for every comparison
                and timestamp, so every lock comparison uses the same instant.

        Returns:
            Whether the lock was taken, and the result that says why.
        """
        now = _domain_now(now)

        # A locked row is PROCESSING, so the lock check comes first to report
        # ALREADY_LOCKED and not NOT_ELIGIBLE.
        if self._is_locked(now):
            return False, ProcessingResult.ALREADY_LOCKED

        if self.status not in [OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]:
            return False, ProcessingResult.NOT_ELIGIBLE

        if not self._can_retry():
            return False, ProcessingResult.MAX_RETRIES_EXCEEDED

        if self.next_retry_at and now < ensure_utc_aware(self.next_retry_at):
            return False, ProcessingResult.RETRY_NOT_DUE

        self.status = OutboxStatus.PROCESSING.value
        self.locked_by = worker_id
        self.locked_until = now + timedelta(minutes=lock_duration_minutes)
        self.last_processed_at = now
        return True, ProcessingResult.SUCCESS

    def mark_published(self, now: datetime | None = None) -> None:
        """Mark message as successfully published.

        Args:
            now: Timestamp to record. Defaults to the active domain's clock.
        """
        now = _domain_now(now)
        self.status = OutboxStatus.PUBLISHED.value
        self.published_at = now
        self.last_processed_at = now
        self.last_error = None
        self._clear_lock()

    def mark_failed(
        self,
        error: Exception,
        retry_policy: RetryPolicy | None = None,
        max_retries: int | None = None,
        now: datetime | None = None,
    ) -> None:
        """Mark processing as failed and schedule retry if applicable.

        Args:
            error: The error that occurred during processing
            retry_policy: The backoff schedule for the next retry. Defaults to
                ``RetryPolicy()``.
            max_retries: Override max retries (uses self.max_retries if None)
            now: Reference time for the failure timestamp and the retry-backoff
                schedule. Defaults to the active domain's clock.
        """
        now = _domain_now(now)
        self.retry_count += 1
        self.last_processed_at = now
        self.last_error = {
            "message": str(error),
            "traceback": traceback.format_exc(),
            "failed_at": now.isoformat(),
            "retry_count": self.retry_count,
        }

        self._clear_lock()

        effective_max_retries = (
            max_retries if max_retries is not None else self.max_retries
        )
        # The claim compares ``retry_count`` with the row's ``max_retries``
        # column. Store the threshold used here so a row kept FAILED stays
        # claimable. Otherwise a configured ``max_attempts`` above the column
        # would leave the row FAILED and never claimed, and it would halt its
        # partition key with no ABANDONED row to show why.
        self.max_retries = effective_max_retries

        if self.retry_count < effective_max_retries:
            self.status = OutboxStatus.FAILED.value
            self._calculate_next_retry(retry_policy or RetryPolicy(), now=now)
        else:
            self.status = OutboxStatus.ABANDONED.value
            self.last_error["reason"] = "Max retries exceeded"

    def mark_abandoned(
        self,
        reason: str,
        now: datetime | None = None,
        cause: str = "Manually abandoned",
    ) -> None:
        """Mark message as permanently failed.

        Args:
            reason: Reason for abandoning the message
            now: Timestamp to record. Defaults to the active domain's clock.
            cause: Short label for what abandoned the row, stored as
                ``last_error["reason"]``.
        """
        now = _domain_now(now)
        self.status = OutboxStatus.ABANDONED.value
        self.last_processed_at = now
        self.last_error = {
            "message": reason,
            "abandoned_at": now.isoformat(),
            "retry_count": self.retry_count,
            "reason": cause,
        }
        self._clear_lock()

    def reset_for_retry(self) -> bool:
        """Reset a failed or abandoned message so the claim can pick it up again.

        The row goes back to ``PENDING`` with ``retry_count`` at 0, no retry
        time and no lock, so it gets the full number of attempts again. A row
        with ``max_retries`` below 1 gets one attempt. ``last_error`` is kept.
        The claim still takes it only after the earlier rows of its partition
        key, in priority and commit order.

        Returns:
            True if reset was successful, False if the row is not ``FAILED``
            or ``ABANDONED`` (nothing is changed then)
        """
        if self.status not in [OutboxStatus.FAILED.value, OutboxStatus.ABANDONED.value]:
            return False

        self.status = OutboxStatus.PENDING.value
        self.retry_count = 0
        # The claim needs ``retry_count < max_retries``, so a row written with
        # ``max_attempts = 0`` would stay pending and never be claimed.
        self.max_retries = max(self.max_retries, 1)
        self.next_retry_at = None
        self._clear_lock()
        return True

    def discard(self, reason: str, now: datetime | None = None) -> bool:
        """Skip a failed or abandoned message for good, keeping the row.

        The row becomes ``DISCARDED``. It is never published, and it no longer
        holds the later rows of its partition key. ``last_error`` keeps its
        entries and gains ``discarded_at`` and ``discard_reason``.

        Args:
            reason: Why the operator skipped the message.
            now: Timestamp to record. Defaults to the active domain's clock.

        Returns:
            True if the row was discarded, False if it is not ``FAILED`` or
            ``ABANDONED`` (nothing is changed then)
        """
        if self.status not in [OutboxStatus.FAILED.value, OutboxStatus.ABANDONED.value]:
            return False

        now = _domain_now(now)
        self.status = OutboxStatus.DISCARDED.value
        self.last_processed_at = now
        self.last_error = {
            **(self.last_error or {}),
            "discarded_at": now.isoformat(),
            "discard_reason": reason,
        }
        self._clear_lock()
        return True

    def release(self) -> bool:
        """Give a claimed row back unpublished, as if it had not been claimed.

        The outbox processor calls this on the later rows of a group in a batch
        after an earlier row of that group fails to publish, so that they wait
        for it. The row goes back to ``PENDING`` with its lock cleared.
        ``retry_count`` and ``next_retry_at`` are left as they are, because the
        row itself did not fail.

        Returns:
            True if the row was released, False if it was not ``PROCESSING``
            (nothing is changed then)
        """
        if self.status != OutboxStatus.PROCESSING.value:
            return False

        self.status = OutboxStatus.PENDING.value
        self._clear_lock()
        return True

    def update_priority(self, new_priority: int) -> None:
        """Set the priority of a ``PENDING`` or ``FAILED`` row.

        A row in any other status keeps its priority.

        Args:
            new_priority: A higher value is claimed first.
        """
        if self.status in [OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]:
            self.priority = new_priority

    def is_ready_for_processing(self, now: datetime | None = None) -> bool:
        """Return whether the row can be processed now.

        Args:
            now: Reference time for the lock/retry comparisons. Defaults to the
                active domain's clock.
        """
        now = _domain_now(now)

        if self.status not in [OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]:
            return False

        if self._is_locked(now) or not self._can_retry():
            return False

        return not (self.next_retry_at and now < ensure_utc_aware(self.next_retry_at))

    def _is_locked(self, now: datetime | None = None) -> bool:
        now = _domain_now(now)
        return bool(
            self.locked_until
            and now < ensure_utc_aware(self.locked_until)
            and self.status == OutboxStatus.PROCESSING.value
        )

    def _can_retry(self) -> bool:
        return self.retry_count < self.max_retries

    def _clear_lock(self) -> None:
        self.locked_until = None
        self.locked_by = None

    def _calculate_next_retry(
        self, retry_policy: RetryPolicy, now: datetime | None = None
    ) -> None:
        now = _domain_now(now)
        delay = retry_policy.delay_seconds(self.retry_count)
        self.next_retry_at = now + timedelta(seconds=delay)


# Recommended indexes for the outbox table.
# ``DomainInfrastructure.initialize_outbox`` applies them to each per-provider
# Outbox.
#
# - The active-set partial index holds only pending and failed rows. Published
#   rows make up most of the table, so the polling index stays small.
#   Its columns follow the claim order (``_CLAIM_ORDER``): priority descending,
#   then commit order.
# - ``(message_id, target_broker)`` is unique for idempotency and for lookup by
#   message id. The outbox holds one row of an event per target broker: one for
#   the internal broker and one for each external broker. The rows share one
#   ``message_id`` and differ only by ``target_broker``, so ``message_id`` alone
#   cannot be unique. The uniqueness depends on a non-NULL ``target_broker``,
#   which the framework always writes (see ``UnitOfWork``). PostgreSQL and
#   SQLite treat each NULL as distinct, so a NULL would defeat idempotency. In
#   single-broker mode the index still enforces one row per ``message_id``,
#   under the internal broker name.
# - ``correlation_id`` supports trace lookups.
# - ``(target_broker, stream_category, partition_key, status)`` backs the
#   claim's hold-back check, which looks for earlier rows of the same group
#   that are neither published nor discarded.
OUTBOX_INDEXES = [
    Index(
        "status",
        "priority",
        "created_at",
        "sequence_number",
        desc=("priority",),
        where=Q(status__in=[OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]),
        name="ix_outbox_active",
    ),
    Index("message_id", "target_broker", unique=True),
    Index("correlation_id"),
    Index(
        "target_broker",
        "stream_category",
        "partition_key",
        "status",
        name="ix_outbox_hold_back",
    ),
]

# ``claim_batch`` takes rows by higher priority first, then by commit order:
# ``created_at``, with ``sequence_number`` ordering the rows of one commit.
# ``id`` says nothing about commit order. It only keeps the order the same on
# every run when the other keys tie. ``find_unprocessed`` and ``claim_batch``
# both use this list, so their orders stay the same.
_CLAIM_ORDER = ["-priority", "created_at", "sequence_number", "id"]

# Commit order without the priority key: the order a group's rows must publish
# in. Matches the tail of ``_CLAIM_ORDER``.
_COMMIT_ORDER = ("created_at", "sequence_number", "id")


@dataclass(frozen=True)
class OutboxLanes:
    """The priority-lane split as the outbox sees it.

    A row is in the backfill lane when lanes are enabled, it targets the
    internal broker, and its priority is below the threshold. Every other row
    is in the primary lane. Rows for an external broker are always primary,
    because lanes apply only to the internal processor. The claim's hold-back
    and :meth:`OutboxProcessor.process_batch` both use this, so they agree on
    which rows share a group.
    """

    enabled: bool
    threshold: int
    internal_broker: str

    @classmethod
    def from_config(cls, config: Any) -> "OutboxLanes":
        """Read the lane split from domain config."""
        lanes_config = config.get("server", {}).get("priority_lanes", {})
        return cls(
            enabled=bool(lanes_config.get("enabled", False)),
            threshold=lanes_config.get("threshold", 0),
            internal_broker=config.get("outbox", {}).get(
                "broker", DEFAULT_TARGET_BROKER
            ),
        )

    def is_backfill(self, target_broker: str, priority: int) -> bool:
        """Return whether a row with these values publishes to the backfill lane."""
        return (
            self.enabled
            and target_broker == self.internal_broker
            and priority < self.threshold
        )

    def group_key(self, row: "Outbox") -> tuple[str, str, str, bool] | None:
        """Return the row's hold-back group, or ``None`` when it has none.

        The group is ``(target_broker, stream_category, partition_key,
        backfill)``, which is the stream the row publishes to. A row without
        both a ``partition_key`` and a ``stream_category`` has no group.
        """
        if row.partition_key is None or row.stream_category is None:
            return None
        return (
            row.target_broker,
            row.stream_category,
            row.partition_key,
            self.is_backfill(row.target_broker, row.priority),
        )

    def lane_index(self, row: "Outbox") -> int | None:
        """Return the row's index in :meth:`hold_back`'s lanes.

        The primary lane is ``0`` and the backfill lane ``1``. A row with no group
        gives ``None``.
        """
        group = self.group_key(row)
        return None if group is None else int(group[3])

    def hold_back(self) -> HoldBack:
        """Return the hold-back rule that ``claim_batch`` passes to the DAO."""
        lanes: tuple[Q, ...] = ()
        if self.enabled:
            backfill = Q(target_broker=self.internal_broker) & Q(
                priority__lt=self.threshold
            )
            primary = ~Q(target_broker=self.internal_broker) | Q(
                priority__gte=self.threshold
            )
            lanes = (primary, backfill)
        return HoldBack(
            group_by=("target_broker", "stream_category", "partition_key"),
            applies=Q(partition_key__isnull=False) & Q(stream_category__isnull=False),
            # Every status but PUBLISHED and DISCARDED holds the group. An
            # ABANDONED row halts its key until an operator retries or
            # discards it.
            holds=Q(
                status__in=[
                    OutboxStatus.PENDING.value,
                    OutboxStatus.PROCESSING.value,
                    OutboxStatus.FAILED.value,
                    OutboxStatus.ABANDONED.value,
                ]
            ),
            order=_COMMIT_ORDER,
            lane_of=self.lane_index,
            lanes=lanes,
        )


def commit_order_key(row: "Outbox") -> tuple[Any, ...]:
    """Return a Python sort key for commit order.

    A NULL ``sequence_number`` sorts last, as in the claim order. ``id`` is left
    out: the store compares it by its column type (a number
    under ``identity_type="integer"``), which ``str`` would not match. A
    stable sort keeps the claim's own order when the other keys tie.
    """
    return (
        ensure_utc_aware(row.created_at),
        row.sequence_number is None,
        row.sequence_number or 0,
    )


@dataclass(frozen=True)
class HaltedKey:
    """A partition key whose first row that still holds the key is abandoned.

    ``head`` is that abandoned row. It holds ``waiting`` later rows of the
    same group, which publish once an operator retries or discards it.
    ``lane`` is ``"primary"`` or ``"backfill"`` (see :class:`OutboxLanes`).
    """

    target_broker: str
    stream_category: str
    partition_key: str
    lane: str
    head: "Outbox"
    waiting: int


class OutboxRepository(BaseRepository):
    """Repository for querying outbox messages with specialized filtering methods."""

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    def _apply_limit_and_execute(
        self, query: "QuerySet", limit: int | None
    ) -> list[Outbox]:
        """Return the rows of *query*, capped at *limit*.

        A *limit* of ``0`` returns no rows. ``None`` or a negative value sets no cap.
        """
        if limit is not None and limit == 0:
            return []

        if limit is not None and limit > 0:
            query = query.limit(limit)

        # The poll path only needs the rows, never the full match count, so
        # skip the adapter's total-count round-trip (a wrapped ``COUNT`` on SQL).
        return cast(list[Outbox], query.all(with_total=False).items)

    def _eligibility_criteria(
        self, now: datetime, target_broker: str | None = None
    ) -> Q:
        """Return the ``Q`` that selects the messages :meth:`claim_batch` treats as ready.

        When *target_broker* is given, only rows for that broker match.
        """
        criteria = Q(
            status__in=[
                OutboxStatus.PENDING.value,
                OutboxStatus.FAILED.value,
                OutboxStatus.PROCESSING.value,
            ]
        )
        # A lock is free at the exact ``locked_until`` instant.
        # ``Outbox._is_locked`` treats only ``now < locked_until`` as locked, so
        # ``__lte`` gives the same answer as the aggregate at that instant. The
        # ``next_retry_at`` boundary below works the same way.
        criteria &= Q(locked_until__isnull=True) | Q(locked_until__lte=now)
        criteria &= Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now)
        criteria &= Q(retry_count__lt=F("max_retries"))
        if target_broker is not None:
            criteria &= Q(target_broker=target_broker)
        return criteria

    def find_unprocessed(
        self,
        limit: int | None = None,
        target_broker: str | None = None,
    ) -> list[Outbox]:
        """Return messages that are ready for processing, without claiming them.

        Readiness and order are the same as for :meth:`claim_batch`. The rows are
        not locked, so use this to inspect the queue and :meth:`claim_batch` to
        process it. The claim's hold-back is not applied, so the list can include a
        partitioned row that :meth:`claim_batch` will not return yet, because an
        earlier row of its key is not published or discarded.

        Args:
            limit: Maximum number of messages to return. ``0`` returns none.
            target_broker: When given, only return rows for this broker.
        """
        if limit is not None and limit == 0:
            return []

        now = self._dao.domain.clock.now()
        query = self._dao.query.filter(self._eligibility_criteria(now, target_broker))

        query = query.order_by(_CLAIM_ORDER)

        return self._apply_limit_and_execute(query, limit)

    def claim_batch(
        self,
        worker_id: str,
        limit: int,
        target_broker: str | None = None,
        lock_duration_minutes: int = DEFAULT_LOCK_DURATION_MINUTES,
        lanes: OutboxLanes | None = None,
    ) -> list[Outbox]:
        """Claim up to *limit* ready messages for *worker_id* and return them.

        The claim sets each row to ``PROCESSING`` and locks it for *worker_id*
        for *lock_duration_minutes*. Each row's ``_version`` advances by one. This
        method follows the :meth:`~protean.infra.dao.DAO.claim` contract.

        A message is ready when:

        - Its status is ``PENDING``, ``FAILED`` or ``PROCESSING``.
        - Its lock is free (``locked_until`` is null or has passed), so a
          ``PROCESSING`` row is ready only after its worker's lock expired.
        - Its ``next_retry_at`` is null or has passed.
        - Its ``retry_count`` is below ``max_retries``.
        - Its ``target_broker`` matches *target_broker*, when given.

        A row with both a ``partition_key`` and a ``stream_category`` waits while
        an earlier row of its group is neither published nor discarded, unless the
        same call claims that earlier row. ADR-0028 sets this hold-back. The group
        is ``(target_broker, stream_category, partition_key, lane)``. The lane
        comes from *lanes*, or from ``[server.priority_lanes]`` when *lanes* is
        ``None``. The claim therefore holds back the later rows of a key behind a
        failed, abandoned or in-flight row. Rows of other keys are still claimed.

        Args:
            worker_id: The worker that holds the lock on each claimed row.
            limit: The most rows to claim. A value ``<= 0`` claims nothing.
            target_broker: When given, claim only rows for this broker.
            lock_duration_minutes: How long the lock on each claimed row lasts.
            lanes: The lane split that sets each row's hold-back group.

        Returns:
            The claimed messages, highest ``priority`` first, then in commit order
            (``created_at``, then ``sequence_number``).
        """
        if limit <= 0:
            return []

        now = self._dao.domain.clock.now()
        if lanes is None:
            lanes = OutboxLanes.from_config(self._dao.domain.config)
        hold_back = lanes.hold_back()

        claimed = cast(
            list[Outbox],
            self._dao.claim(
                criteria=self._eligibility_criteria(now, target_broker),
                claim_fields={
                    "status": OutboxStatus.PROCESSING.value,
                    "locked_by": worker_id,
                    "locked_until": now + timedelta(minutes=lock_duration_minutes),
                    "last_processed_at": now,
                },
                limit=limit,
                order_by=_CLAIM_ORDER,
                hold_back=hold_back,
            ),
        )

        # Trace-validation hook, off by default. Each claimed row is PROCESSING
        # under this worker's lock. This state change is the Claim transition of
        # ``specs/Outbox.tla``. The poll loop skips the per-row work unless a capture is
        # running.
        if outbox_trace.is_active():
            for row in claimed:
                outbox_trace.record(
                    action="claim", worker=worker_id, message=str(row.id)
                )

        return claimed

    def find_failed(self, limit: int | None = PAGE_SIZE) -> list[Outbox]:
        """Return ``FAILED`` rows, most recently processed first.

        Args:
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(status=OutboxStatus.FAILED.value)
        query = query.order_by("-last_processed_at")

        return self._apply_limit_and_execute(query, limit)

    def find_abandoned(self, limit: int | None = PAGE_SIZE) -> list[Outbox]:
        """Return ``ABANDONED`` rows, most recently processed first.

        Args:
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(status=OutboxStatus.ABANDONED.value)
        query = query.order_by("-last_processed_at")

        return self._apply_limit_and_execute(query, limit)

    def find_halted(self, lanes: OutboxLanes | None = None) -> list[HaltedKey]:
        """List the partition keys that an abandoned row halts.

        A key is halted when the earliest row of its group that still holds
        the group is ``ABANDONED``. The group, the holding statuses and the
        order are the ones :meth:`claim_batch` uses, so the claim holds every
        later row of a listed key. A key is listed even when no row waits
        behind the abandoned one (``waiting`` is 0).

        Args:
            lanes: The lane split to group rows by. Defaults to
                ``[server.priority_lanes]`` in domain config, as in
                :meth:`claim_batch`.

        Returns:
            One :class:`HaltedKey` per halted group, in the commit order of
            the abandoned rows. There is no page cap. The scan pages through
            the rows by offset, so a row whose status changes during the scan
            can be missed or listed twice.
        """
        if lanes is None:
            lanes = OutboxLanes.from_config(self._dao.domain.config)
        hold_back = lanes.hold_back()
        lane_filters: tuple[Q, ...] = hold_back.lanes or (Q(),)

        abandoned_query = self._dao.query.filter(
            Q(status=OutboxStatus.ABANDONED.value) & hold_back.applies
        ).order_by(list(_COMMIT_ORDER))

        halted: list[HaltedKey] = []
        offset = 0
        while True:
            page = cast(
                list[Outbox],
                abandoned_query.offset(offset)
                .limit(PAGE_SIZE)
                .all(with_total=False)
                .items,
            )
            for row in page:
                lane_index = lanes.lane_index(row)
                # ``hold_back.applies`` in the query already keeps out rows
                # with no group.
                assert lane_index is not None
                group = (
                    Q(
                        target_broker=row.target_broker,
                        stream_category=row.stream_category,
                        partition_key=row.partition_key,
                    )
                    & hold_back.applies
                    & lane_filters[lane_index]
                    & hold_back.holds
                )
                earlier = group & _earlier_than(row, hold_back.order)
                if self._dao.query.filter(earlier).count() > 0:
                    continue
                halted.append(
                    HaltedKey(
                        target_broker=row.target_broker,
                        stream_category=cast(str, row.stream_category),
                        partition_key=cast(str, row.partition_key),
                        lane="backfill" if lane_index == 1 else "primary",
                        head=row,
                        waiting=self._dao.query.filter(group).count() - 1,
                    )
                )
            if len(page) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
        return halted

    def save_operator_change(
        self, row: Outbox, read_status: str, read_retry_count: int
    ) -> bool:
        """Save an operator's retry or discard of ``row``.

        ``row`` holds the change made by :meth:`Outbox.reset_for_retry` or
        :meth:`Outbox.discard`. The write succeeds only while the stored row still
        has ``read_status``, ``read_retry_count`` and the version ``row`` was read
        at. The write advances the stored version by one.

        A worker that claims a failed row moves it to ``PROCESSING``. A failed
        attempt raises ``retry_count``. After either change, the write matches no
        row. Without this guard, the worker would publish a discarded row, or a
        second worker would claim a retried one.

        Another operator's retry, followed by a worker's failed attempts, can
        leave the status and retry count equal to the read values. Every such
        write advances the version, a claim included. ``save_operator_change``
        then finds no row at the read version. A stale discard or retry therefore
        does not overwrite the newer failure.

        Inside a Unit of Work on the memory provider, the write matches rows in
        the session's copy. A change another session commits before the Unit
        of Work does makes the flush or commit raise
        :class:`~protean.exceptions.ExpectedVersionError`.

        Returns:
            True if the row was written, False if it changed in the meantime
            (nothing is written then)
        """
        values = {
            field: getattr(row, field)
            for field in (
                "status",
                "retry_count",
                "max_retries",
                "next_retry_at",
                "last_processed_at",
                "last_error",
                "locked_by",
                "locked_until",
            )
        }
        values["_version"] = row._version + 1
        guard = Q(
            id=row.id,
            status=read_status,
            retry_count=read_retry_count,
            _version=row._version,
        )
        return self._dao.update_all(guard, values) > 0

    def find_published(self, limit: int | None = PAGE_SIZE) -> list[Outbox]:
        """Return ``PUBLISHED`` rows, most recently published first.

        Args:
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(status=OutboxStatus.PUBLISHED.value)
        query = query.order_by("-published_at")

        return self._apply_limit_and_execute(query, limit)

    def find_processing(self, limit: int | None = PAGE_SIZE) -> list[Outbox]:
        """Return ``PROCESSING`` rows, most recently processed first.

        Args:
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(status=OutboxStatus.PROCESSING.value)
        query = query.order_by("-last_processed_at")

        return self._apply_limit_and_execute(query, limit)

    def find_by_stream(
        self, stream_name: str, limit: int | None = PAGE_SIZE
    ) -> list[Outbox]:
        """Return the rows of *stream_name*, newest first.

        Args:
            stream_name: Name of the stream to filter by
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(stream_name=stream_name)
        query = query.order_by("-created_at")

        return self._apply_limit_and_execute(query, limit)

    def find_by_message_id(
        self, message_id: str, target_broker: str | None = None
    ) -> Outbox | None:
        """Return one outbox row with *message_id*.

        In multi-broker mode the outbox holds one row of a published event per
        target broker, so ``message_id`` is not unique on its own. Without
        *target_broker*, the first matching row is returned.
        :meth:`find_all_by_message_id` returns every per-broker row.

        Args:
            message_id: The ``headers.id`` of the message.
            target_broker: The broker of the unique ``(message_id, target_broker)``
                row.

        Returns:
            The matching Outbox message, or None if not found
        """
        criteria = {"message_id": message_id}
        if target_broker is not None:
            criteria["target_broker"] = target_broker
        results = cast(list[Outbox], self._dao.query.filter(**criteria).all().items)
        return results[0] if results else None

    def find_all_by_message_id(self, message_id: str) -> list[Outbox]:
        """Find every outbox row sharing a message ID.

        A published event is dual-written once per target broker, so a single
        ``message_id`` can map to several rows, one per ``target_broker``.

        Args:
            message_id: The message ID to look up

        Returns:
            All Outbox messages with the given message ID (possibly empty)
        """
        return cast(
            list[Outbox], self._dao.query.filter(message_id=message_id).all().items
        )

    def find_by_message_type(
        self, message_type: str, limit: int | None = PAGE_SIZE
    ) -> list[Outbox]:
        """Return the rows of *message_type*, newest first.

        Args:
            message_type: Type of the message (event/command name)
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(type=message_type)
        query = query.order_by("-created_at")

        return self._apply_limit_and_execute(query, limit)

    def find_by_priority(
        self, min_priority: int = 1, limit: int | None = PAGE_SIZE
    ) -> list[Outbox]:
        """Return the rows with a priority of at least *min_priority*, highest first.

        Args:
            min_priority: The lowest priority to include.
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(priority__gte=min_priority)
        query = query.order_by("-priority")

        return self._apply_limit_and_execute(query, limit)

    def find_by_correlation_id(
        self, correlation_id: str, limit: int | None = PAGE_SIZE
    ) -> list[Outbox]:
        """Return the rows with *correlation_id*, newest first.

        Args:
            correlation_id: The tracing id that links the rows.
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(correlation_id=correlation_id)
        query = query.order_by("-created_at")

        return self._apply_limit_and_execute(query, limit)

    def find_by_causation_id(
        self, causation_id: str, limit: int | None = PAGE_SIZE
    ) -> list[Outbox]:
        """Return the rows that a parent message caused, newest first.

        Args:
            causation_id: Causation ID (parent message's headers.id) to filter by
            limit: The most rows to return. ``None`` returns every row.
        """
        query = self._dao.query.filter(causation_id=causation_id)
        query = query.order_by("-created_at")

        return self._apply_limit_and_execute(query, limit)

    def find_stale_processing(self, stale_threshold_minutes: int = 10) -> list[Outbox]:
        """Return the ``PROCESSING`` rows with a stale lock, oldest first.

        Args:
            stale_threshold_minutes: Minutes since ``last_processed_at`` after
                which a ``PROCESSING`` row counts as stale.
        """
        threshold_time = self._dao.domain.clock.now() - timedelta(
            minutes=stale_threshold_minutes
        )

        query = self._dao.query.filter(
            status=OutboxStatus.PROCESSING.value, last_processed_at__lt=threshold_time
        )
        query = query.order_by("last_processed_at")

        return cast(list[Outbox], query.all().items)

    def find_recent(
        self, hours: int = 24, limit: int | None = PAGE_SIZE
    ) -> list[Outbox]:
        """Return the rows created in the last *hours* hours, newest first.

        Args:
            hours: The age limit in hours, measured from ``created_at``.
            limit: The most rows to return. ``None`` returns every row.
        """
        threshold_time = self._dao.domain.clock.now() - timedelta(hours=hours)

        query = self._dao.query.filter(created_at__gte=threshold_time)
        query = query.order_by("-created_at")

        return self._apply_limit_and_execute(query, limit)

    def find_retry_ready(self, limit: int | None = PAGE_SIZE) -> list[Outbox]:
        """Return ``FAILED`` rows due for retry, highest priority first.

        Args:
            limit: The most rows to return. ``None`` returns every row.
        """
        current_time = self._dao.domain.clock.now()

        query = self._dao.query.filter(
            status=OutboxStatus.FAILED.value, next_retry_at__lte=current_time
        ).order_by("-priority")

        return self._apply_limit_and_execute(query, limit)

    def count_by_status(self, target_broker: str | None = None) -> dict[str, int]:
        """Return the row count of each status, keyed by status value.

        Args:
            target_broker: Count only rows bound for this broker.
                ``OutboxProcessor`` applies the same filter when
                ``outbox.external_brokers`` is set. A caller then sees each
                processor's own backlog. ``None`` counts every row. A single
                processor owns every row, so it passes ``None``. A filter on the
                column would miss the NULL in rows written before the field was
                populated. ``_coerce_target_broker`` coerces those rows on read in
                Python and not in the query.
        """
        return {
            status.value: (
                self._dao.query.filter(
                    status=status.value, target_broker=target_broker
                ).count()
                if target_broker is not None
                else self._dao.query.filter(status=status.value).count()
            )
            for status in OutboxStatus
        }

    def _cleanup_batch_size(self) -> int:
        """Resolve the cleanup batch size from ``[outbox.cleanup]`` config.

        Reads from the repository's own domain (not the ``current_domain``
        global) so cleanup works in standalone/cron usage with no active domain
        context. Defaults to 5000 when unset, matching ``domain.config``.
        """
        return cast(
            int,
            self._dao.domain.config.get("outbox", {})
            .get("cleanup", {})
            .get("batch_size", 5000),
        )

    def cleanup_old_published(
        self, older_than_hours: int = 168, batch_size: int | None = None
    ) -> int:
        """Delete published messages older than *older_than_hours* and return the count.

        Age is measured from ``published_at``.

        Args:
            older_than_hours: The retention period in hours.
            batch_size: Rows to delete per batch. Defaults to the
                ``[outbox.cleanup]`` config value (5000).
        """
        threshold_time = self._dao.domain.clock.now() - timedelta(
            hours=older_than_hours
        )

        return self._delete_in_batches(
            Q(status=OutboxStatus.PUBLISHED.value, published_at__lt=threshold_time),
            batch_size if batch_size is not None else self._cleanup_batch_size(),
        )

    def cleanup_old_abandoned(
        self, older_than_hours: int = 720, batch_size: int | None = None
    ) -> int:
        """Delete abandoned messages older than *older_than_hours* and return the count.

        Age is measured from ``last_processed_at``. Abandoned rows with a
        ``partition_key`` are kept whatever their age.

        Args:
            older_than_hours: The retention period in hours.
            batch_size: Rows to delete per batch. Defaults to
                ``outbox.cleanup.batch_size`` (5000).
        """
        threshold_time = self._dao.domain.clock.now() - timedelta(
            hours=older_than_hours
        )

        return self._delete_in_batches(
            Q(
                status=OutboxStatus.ABANDONED.value,
                last_processed_at__lt=threshold_time,
                # A keyed abandoned row holds back the later rows of its key.
                # Deleting it would let the key move on with a gap.
                partition_key__isnull=True,
            ),
            batch_size if batch_size is not None else self._cleanup_batch_size(),
        )

    def cleanup_old_discarded(
        self, older_than_hours: int = 720, batch_size: int | None = None
    ) -> int:
        """Delete discarded messages older than *older_than_hours* and return the count.

        Age is measured from ``last_processed_at``. A discarded row no longer
        holds its partition key. Rows with a ``partition_key`` are therefore
        deleted too.

        Args:
            older_than_hours: The retention period in hours.
            batch_size: Rows to delete per batch. Defaults to
                ``outbox.cleanup.batch_size`` (5000).
        """
        threshold_time = self._dao.domain.clock.now() - timedelta(
            hours=older_than_hours
        )

        return self._delete_in_batches(
            Q(
                status=OutboxStatus.DISCARDED.value,
                last_processed_at__lt=threshold_time,
            ),
            batch_size if batch_size is not None else self._cleanup_batch_size(),
        )

    def cleanup_old_messages(
        self,
        published_retention_hours: int = 168,
        abandoned_retention_hours: int = 720,
        batch_size: int | None = None,
    ) -> dict[str, int]:
        """Delete old published, abandoned and discarded messages.

        Each status is cleaned as :meth:`cleanup_old_published`,
        :meth:`cleanup_old_abandoned` and :meth:`cleanup_old_discarded` do.

        Args:
            published_retention_hours: The retention period in hours for published
                messages.
            abandoned_retention_hours: The retention period in hours for abandoned
                and discarded messages.
            batch_size: Rows to delete per batch. Defaults to
                ``outbox.cleanup.batch_size`` (5000).

        Returns:
            The deleted counts under ``"published"``, ``"abandoned"``,
            ``"discarded"`` and ``"total"``.
        """
        published_count = self.cleanup_old_published(
            older_than_hours=published_retention_hours, batch_size=batch_size
        )
        abandoned_count = self.cleanup_old_abandoned(
            older_than_hours=abandoned_retention_hours, batch_size=batch_size
        )

        discarded_count = self.cleanup_old_discarded(
            older_than_hours=abandoned_retention_hours, batch_size=batch_size
        )

        total_count = published_count + abandoned_count + discarded_count

        return {
            "published": published_count,
            "abandoned": abandoned_count,
            "discarded": discarded_count,
            "total": total_count,
        }


def backfill_suffix_from_config(config: Any) -> str:
    """Return the configured ``[server.priority_lanes].backfill_suffix``.

    A partition key must not equal this suffix (ADR-0028 decision 3). The unit
    of work and outbox reconciliation both validate keys against it, so both
    read it through this helper and share one default.
    """
    suffix: str = (
        config.get("server", {})
        .get("priority_lanes", {})
        .get("backfill_suffix", "backfill")
    )
    return suffix


def _outbox_provider_names(domain: Any) -> list[str]:
    """Return the database providers that get outbox processors, in ``domain.databases`` order.

    A provider qualifies when it is managed and a concrete aggregate names it in
    its ``database`` option. Event-sourced aggregates count. Abstract aggregates
    and the framework's internal elements do not.
    """
    # The unit of work writes outbox rows only to the providers of the
    # aggregates it persists, so a provider no aggregate names would get a
    # processor that polls an empty table. An abstract aggregate is skipped
    # because a concrete subclass does not inherit its ``database``.
    used = {
        record.cls.meta_.database
        for record in domain.registry.aggregates.values()
        if not getattr(record.cls.meta_, "abstract", False)
    }
    return [
        name
        for name, provider in domain.databases.items()
        if provider._managed and name in used
    ]


def _resolve_outboxed_event_class(
    domain: Any, message: Any, provider_name: str
) -> "type[BaseEvent] | None":
    """Return the event class the unit of work writes outbox rows for *message* as, or ``None``.

    ``None`` means reconciliation writes no row for *message* in
    *provider_name*'s outbox. A message qualifies when its type string resolves
    in this domain's registry to an event that is ``part_of`` an aggregate on
    *provider_name*. An older event version resolves through the upcaster chain
    to the current class.

    Messages that do not qualify include another domain's events in a shared
    store, foreign types mapped with ``register_external_event``, commands,
    process manager transition events, and events of aggregates on another
    provider.
    """
    headers = message.metadata.headers if message.metadata else None
    type_string = headers.type if headers else None
    if not type_string:
        return None

    # Type strings start with the domain name in CamelCase, so domains whose
    # names give the same CamelCase form (``my-domain``, ``my_domain``) cannot
    # be told apart here.
    element_cls = domain._events_and_commands.get(type_string)
    # The unit of work only writes the class's own current type, so a direct
    # match must equal it. ``register_external_event`` refuses a second type
    # string for a class the domain holds, so this guard is defensive.
    if element_cls is not None and element_cls.__type__ != type_string:
        return None
    if element_cls is None:
        element_cls = domain._upcaster_chain.resolve_event_class(type_string)
    if element_cls is None or element_cls.element_type != DomainObjects.EVENT:
        return None

    # ``register_external_event`` maps a foreign type string to the foreign
    # class, which keeps its ``part_of``. Only events in this domain's own
    # registry are raised here.
    record = domain._domain_registry._elements[DomainObjects.EVENT.value].get(
        fqn(element_cls)
    )
    if record is None or record.cls is not element_cls:
        return None

    part_of = getattr(element_cls.meta_, "part_of", None)
    if part_of is None or part_of.element_type != DomainObjects.AGGREGATE:
        return None
    if part_of.meta_.database != provider_name:
        return None
    return cast("type[BaseEvent]", element_cls)


def _is_repairable_event(domain: Any, message: Any, provider_name: str) -> bool:
    """Return whether reconcile may rebuild the outbox rows of *message*.

    A state-based aggregate's event does not qualify. Its saved change is the
    relational row, and on a transactional provider that row commits or rolls
    back with its outbox rows.
    """
    event_cls = _resolve_outboxed_event_class(domain, message, provider_name)
    return event_cls is not None and bool(
        event_cls.meta_.part_of.meta_.is_event_sourced
    )


def _has_event_sourced_aggregate(domain: Any, provider_name: str) -> bool:
    return any(
        record.cls.meta_.is_event_sourced and record.cls.meta_.database == provider_name
        for record in domain.registry.aggregates.values()
        if not getattr(record.cls.meta_, "abstract", False)
    )


def _published_external_brokers(
    domain: Any, message: Any, provider_name: str, external_brokers: list[str]
) -> list[str]:
    """Return the external brokers that should hold a row for ``message``."""
    if not external_brokers:
        return []
    event_cls = _resolve_outboxed_event_class(domain, message, provider_name)
    if event_cls is None or not getattr(event_cls.meta_, "published", False):
        return []
    return external_brokers


def _rebuilt_partition_key(
    message: Any, partition_keys: dict[str, str], backfill_suffix: str
) -> str | None:
    """Return the ``partition_key`` the unit of work would have set for *message*.

    Categories without a ``sequential_by`` handler have no key, so the event is
    only rebuilt for a partitioned category. The function raises
    ``DeserializationError`` or ``ValidationError`` when the stored event no
    longer loads or its key no longer validates. That happens when the payload
    schema, ``sequential_by`` or ``backfill_suffix`` changed after the event was
    written.
    """
    from protean.core.unit_of_work import UnitOfWork  # noqa: PLC0415 - circular

    domain_meta = message.metadata.domain
    category = getattr(domain_meta, "stream_category", None)
    if not category or category not in partition_keys:
        return None

    return UnitOfWork._extract_partition_key(
        message.to_domain_object(), partition_keys, backfill_suffix
    )


def _cleanup_cutoff(domain: Any, outbox_config: dict[str, Any]) -> datetime:
    """Return the oldest event time whose outbox rows cleanup cannot have deleted yet.

    Uses the shorter of ``outbox.cleanup.published_retention_hours`` and
    ``outbox.cleanup.abandoned_retention_hours``, with the same defaults the
    outbox processor uses.
    """
    cleanup_config = outbox_config.get("cleanup", {})
    retention_hours = min(
        cleanup_config.get("published_retention_hours", 168),
        cleanup_config.get("abandoned_retention_hours", 720),
    )
    now: datetime = domain.clock.now()
    return now - timedelta(hours=retention_hours)


def _written_after(message: Any, cutoff: datetime) -> bool:
    """Return whether *message* was written at or after *cutoff*.

    A message with no stored time does not count. Its age is unknown, so
    cleanup may already have deleted its row.
    """
    headers = message.metadata.headers if message.metadata else None
    written_at = headers.time if headers else None
    if written_at is None:
        return False
    return ensure_utc_aware(written_at) >= cutoff


def reconcile_outbox(
    domain: Any, provider_name: str = "default", limit: int = 1000
) -> int:
    """Write outbox rows for stored events that lack them, and return the count.

    An event in the event store with no outbox row gets one.

    Returns ``0`` without reading the event store when the domain has no
    outbox, or when no event-sourced aggregate is on ``provider_name``.
    Raises ``ConfigurationError`` when the domain has an outbox and
    ``provider_name`` names no outbox.
    Otherwise the function reads the most recent ``limit`` messages of
    ``$all``, and repairs every event of the kinds described below that has
    no internal outbox row. ``limit`` counts every message in ``$all``,
    including ones the function skips. A snapshot row older than the newest
    message of ``$all`` also counts toward ``limit``. Each such snapshot among
    the newest rows leaves one message fewer to check.

    Only events raised by this domain's event-sourced aggregates on
    ``provider_name`` are repaired. For an event-sourced aggregate the event
    store holds the aggregate's state. For a state-based aggregate the
    relational row is the state, and on a transactional provider that row
    commits or rolls back together with its outbox rows. A state-based
    aggregate's event with no outbox row therefore has no saved change. The
    function skips such an event whether or not the aggregate row exists. Some
    providers, such as Elasticsearch, keep writes without a transaction. On
    those, the function does not repair a lost outbox row whose aggregate row
    was saved.

    The function also skips:

    - another domain's events in a shared store,
    - commands, because a stored command with no row can come from a rollback,
    - process manager transition events,
    - events of aggregates on other providers, and
    - foreign types mapped with ``register_external_event``.

    A rebuilt row carries the ``partition_key`` the unit of work would have set,
    and the default ``priority``. If the key can no longer be computed, the row
    is saved as abandoned and an error is logged.

    A ``published`` event also gets a row for each broker in
    ``outbox.external_brokers`` that it lacks. The function skips a message whose
    internal row exists. A broker added to ``external_brokers`` later therefore
    gets no rows for older events.

    Events older than the shorter of ``outbox.cleanup.published_retention_hours``
    and ``outbox.cleanup.abandoned_retention_hours`` are skipped, and so are
    events with no stored time.

    The sweep can run beside another sweep, and beside a live unit of work
    that has appended its events and not yet saved their outbox rows. Both
    write through ``save_if_absent``. The first writer of a row keeps it, and the
    other skips its copy. On SQLite a sweep can instead fail with
    ``database is locked`` while the unit of work holds the write lock.
    Elasticsearch has no unique index. Two writers that save the same row at the
    same moment can each keep a copy.

    The return value counts the rows this call wrote, internal and external.
    It leaves out a row skipped because a row with the same ``message_id`` and
    ``target_broker`` was already saved. With the in-memory provider, the count
    also leaves out a row that the commit drops. The commit drops a row when
    another writer committed the same row first.
    """
    if not getattr(domain, "has_outbox", False):
        return 0

    # Enter the passed domain's context so the event store, repositories, and
    # the UnitOfWork below all resolve against THIS domain regardless of what
    # the caller has active. domain_context is re-entrant, so this is safe when
    # the caller (the CLI, the engine startup sweep) is already inside it.
    with domain.domain_context():
        # Look the provider up before the event-sourced check: no aggregate
        # names an unknown provider, so that check alone would report success.
        try:
            domain._get_outbox_repo(provider_name)
        except KeyError as exc:
            raise ConfigurationError(
                f"No outbox for provider {provider_name!r}."
            ) from exc
        # Only event-sourced aggregates' events are repaired, so a provider with
        # none has nothing to repair and skips the read of ``$all``.
        if not _has_event_sourced_aggregate(domain, provider_name):
            return 0
        return _reconcile_outbox(domain, provider_name, limit)


def _reconcile_outbox(domain: Any, provider_name: str, limit: int) -> int:
    from protean.core.unit_of_work import UnitOfWork  # noqa: PLC0415 - circular

    store = domain.event_store
    last = store.read_last_message("$all")
    if last is None:
        return 0

    outbox_config = domain.config.get("outbox", {})
    internal_broker = outbox_config.get("broker", DEFAULT_TARGET_BROKER)
    external_brokers: list[str] = outbox_config.get("external_brokers", [])
    outbox_repo = domain._get_outbox_repo(provider_name)

    missing, existing_brokers = _messages_missing_internal_row(
        domain, provider_name, last, limit, outbox_repo, outbox_config, internal_broker
    )
    if not missing:
        return 0

    partition_keys = domain._partition_keys
    backfill_suffix = backfill_suffix_from_config(domain.config)

    saved: list[Any] = []
    with UnitOfWork() as uow:
        # The rebuilt rows form one commit, so number them in event store
        # order the way the Unit of Work numbers the events of a commit.
        for sequence_number, message in enumerate(missing):
            partition_key, abandon_reason = _rebuilt_partition_key_or_reason(
                message, partition_keys, backfill_suffix
            )

            # The unit of work writes one row per external broker for a
            # ``published`` event, all in the same commit as the internal row.
            # Neither the ``published`` flag nor ``external_brokers`` is stored
            # with the event, so both come from the current settings.
            target_brokers = [internal_broker] + [
                broker
                for broker in _published_external_brokers(
                    domain, message, provider_name, external_brokers
                )
                if broker not in existing_brokers[message.metadata.headers.id]
            ]

            saved += _save_rebuilt_rows(
                outbox_repo,
                message,
                sequence_number,
                target_brokers,
                partition_key,
                abandon_reason,
            )

    # In memory, ``save_if_absent`` only stages a row, and the commit drops it
    # when another writer committed the same row first. Such a row was not
    # written by this call.
    schema_name = outbox_repo._dao.schema_name
    return sum(1 for row in saved if (schema_name, row.id) not in uow._dropped_rows)


# The ids of one broker lookup are sent as bind parameters. MSSQL accepts about
# 2,100 per statement and older SQLite builds 999, and ``limit`` is set by the
# caller, so the lookup sends the ids in chunks of this size.
_BROKER_LOOKUP_CHUNK_SIZE = 500


def _existing_brokers_by_message(
    outbox_repo: Any, message_ids: list[str]
) -> dict[str, set[str]]:
    """Return, per message id, the target brokers that already hold an outbox row.

    An id in *message_ids* with no row maps to an empty set.
    """
    existing: dict[str, set[str]] = {message_id: set() for message_id in message_ids}
    for start in range(0, len(message_ids), _BROKER_LOOKUP_CHUNK_SIZE):
        chunk = message_ids[start : start + _BROKER_LOOKUP_CHUNK_SIZE]
        # ``only()`` skips loading each row's event payload, and
        # ``limit(None)`` keeps the query's default limit from dropping rows.
        rows = (
            outbox_repo._dao.query.filter(message_id__in=chunk)
            .only("message_id", "target_broker")
            .limit(None)
            .all(with_total=False)
            .items
        )
        for row in rows:
            # A projected record skips the model's validators, so a legacy row
            # holding NULL is coerced here as it is on a full read.
            existing[row.message_id].add(_coerce_target_broker(row.target_broker))
    return existing


def _global_position(message: Any) -> int:
    return cast(int, message.metadata.event_store.global_position)


def _tail_messages(store: Any, tail: int, limit: int) -> list[Any]:
    """Return the event and command messages among the newest *limit* rows of ``$all``.

    The messages come in ascending ``global_position`` order. A snapshot row
    counts toward *limit* and is not returned. A row above *tail* is neither
    returned nor counted. When the newest span has a gap, the function reads one
    window of *limit* positions per step. A gap of many positions then costs
    about one read per *limit* positions it spans.
    """
    start = max(0, tail - limit + 1)
    messages = [
        m
        for m in store.read("$all", position=start, limit=limit)
        if _global_position(m) <= tail
    ]
    # ``limit`` rows in a span of ``limit`` positions means the span has no gap
    # and no snapshot row, so this one read is the whole window. A span that
    # starts at position 0 has no older rows to look for.
    if start == 0 or len(messages) >= limit:
        return sorted(messages, key=_global_position)

    # The span is short of ``limit`` rows. ``read`` drops snapshot rows, so its
    # result cannot tell a gap from a snapshot, and the walk reads with the
    # snapshot positions to count both. Each window spans ``limit`` positions
    # and reads ``limit`` rows from its low end, so it covers every row in it.
    # When the window has fewer than ``limit`` rows, the read also returns rows
    # above ``hi``, and the ``<= hi`` filter drops them.
    found: list[Any] = []
    need = limit
    hi = tail
    while True:
        low = max(0, hi - limit + 1)
        window_messages, snapshot_positions = store._read_with_snapshot_positions(
            "$all", position=low, limit=limit
        )
        ranked: list[tuple[int, Any]] = [
            (_global_position(m), m)
            for m in window_messages
            if _global_position(m) <= hi
        ] + [(position, None) for position in snapshot_positions if position <= hi]
        newest = sorted(ranked, key=lambda row: row[0], reverse=True)[:need]
        need -= len(newest)
        found += [message for _, message in newest if message is not None]
        if need == 0 or low == 0:
            return sorted(found, key=_global_position)
        hi = low - 1


def _messages_missing_internal_row(
    domain: Any,
    provider_name: str,
    last: Any,
    limit: int,
    outbox_repo: Any,
    outbox_config: dict[str, Any],
    internal_broker: str,
) -> tuple[list[Any], dict[str, set[str]]]:
    """Return the repairable events that have no internal outbox row.

    The events come from the newest *limit* rows of ``$all`` at or below *last*.
    Each was written at or after the cleanup cutoff. They come in
    ``global_position`` order. A snapshot row counts toward *limit*.

    The second value maps the message id of each repairable event that passes the
    cutoff to the brokers that already hold its row. The result is ``([], {})``
    when no event in the window passes the cutoff. It is also ``([], {})`` when
    every event that passes has its internal row.
    """
    store = domain.event_store
    tail = last.metadata.event_store.global_position
    messages = _tail_messages(store, tail, limit)

    # Every repairable event in the window is checked. Several processes can
    # write to one domain, so another process can commit after a crash and
    # leave the lost row behind its own event.
    # Cleanup deletes delivered rows, abandoned rows without a partition key
    # and discarded rows once they pass their retention, and a deleted row
    # looks the same as one lost in a crash. An event is never older than its
    # row's ``published_at`` or ``last_processed_at``, so skipping events older
    # than the shorter retention skips every row cleanup could have deleted.
    cutoff = _cleanup_cutoff(domain, outbox_config)
    qualifying = [
        m
        for m in messages
        if _is_repairable_event(domain, m, provider_name) and _written_after(m, cutoff)
    ]
    if not qualifying:
        return [], {}

    existing_brokers = _existing_brokers_by_message(
        outbox_repo, [m.metadata.headers.id for m in qualifying]
    )
    # Only a missing internal row marks a lost commit: the unit of work saves
    # all of a message's rows in one commit.
    missing = [
        m
        for m in qualifying
        if internal_broker not in existing_brokers[m.metadata.headers.id]
    ]
    if not missing:
        return [], {}

    return missing, existing_brokers


def _rebuilt_partition_key_or_reason(
    message: Any, partition_keys: dict[str, str], backfill_suffix: str
) -> tuple[str | None, str | None]:
    """Return the rebuilt key of *message*, or why its rows are saved as abandoned.

    The second value is set only when the key cannot be computed.
    """
    try:
        return (
            _rebuilt_partition_key(message, partition_keys, backfill_suffix),
            None,
        )
    except (DeserializationError, ValidationError) as exc:
        # A row without its key would be published to the base
        # category, where no partitioned handler reads it.
        abandon_reason = f"partition_key could not be computed: {exc}"
        logger.error(
            "outbox.reconcile: saving the row(s) for message %s as "
            "abandoned, because its %s",
            message.metadata.headers.id,
            abandon_reason,
        )
        return None, abandon_reason


def _save_rebuilt_rows(
    outbox_repo: Any,
    message: Any,
    sequence_number: int,
    target_brokers: list[str],
    partition_key: str | None,
    abandon_reason: str | None,
) -> list[Any]:
    """Save a rebuilt row of *message* per target broker, and return the saved rows.

    A row that already exists is skipped and not returned.
    """
    domain_meta = message.metadata.domain
    saved = []
    for target_broker in target_brokers:
        # ``priority`` is left at its default: the original request's
        # priority is not stored with the event.
        outbox_message = Outbox.create_message(
            message_id=message.metadata.headers.id,
            stream_name=message.metadata.headers.stream,
            message_type=message.metadata.headers.type,
            data=message.data,
            metadata=message.metadata,
            correlation_id=getattr(domain_meta, "correlation_id", None),
            causation_id=getattr(domain_meta, "causation_id", None),
            sequence_number=sequence_number,
            target_broker=target_broker,
            partition_key=partition_key,
            stream_category=getattr(domain_meta, "stream_category", None),
        )
        if abandon_reason is not None:
            outbox_message.mark_abandoned(abandon_reason, cause="Invalid partition key")
        # A live unit of work, or another sweep, may write this row after
        # _messages_missing_internal_row checked for it. Its row is kept and
        # this one skipped.
        row = outbox_repo._dao.save_if_absent(outbox_message)
        if row is not None:
            saved.append(row)
    return saved
