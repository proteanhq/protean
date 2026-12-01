"""Outbox processor that publishes committed outbox rows to a broker."""

import asyncio
import logging
from typing import TYPE_CHECKING, Any, cast

from typing_extensions import override

from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.infra.broker import Broker
from protean.port.broker import BrokerCapabilities
from protean.utils import ensure_utc_aware, outbox_trace
from protean.utils.backoff import AdaptiveBackoff
from protean.utils.eventing import Message
from protean.utils.outbox import (
    Outbox,
    OutboxLanes,
    OutboxRepository,
    commit_order_key,
    invalid_partition_key_reason,
)
from protean.utils.telemetry import get_domain_metrics, get_tracer, set_span_error

from .subscription import BaseSubscription

if TYPE_CHECKING:
    from protean.server.engine import Engine

logger = logging.getLogger(__name__)


def _log_claim_taken_over(message: Outbox) -> None:
    """Log a write to the row after this worker's claim on ``message``.

    The write is most often another worker's claim.
    """
    logger.warning(
        "outbox.message_already_claimed",
        extra={"message_id": message.message_id[:8]},
    )


def _still_claimed(fresh: Outbox, claimed: Outbox) -> bool:
    """Return whether ``fresh`` still has the version that this worker's claim gave ``claimed``.

    ``fresh`` is the row as read now. Logs ``outbox.message_already_claimed``
    when the versions differ. Every claim and every save advances the row's
    version. A different version means that someone wrote the row after this
    worker's claim. The write is another worker's claim, or a save by any
    worker, this one included.
    """
    if fresh._version == claimed._version:
        return True
    _log_claim_taken_over(claimed)
    return False


def _in_group_commit_order(messages: list[Outbox], lanes: OutboxLanes) -> list[Outbox]:
    """Reorder *messages* so each hold-back group's rows are in commit order.

    The built-in claim already returns a group's rows in commit order: it
    skips a row whose earlier group rows do not sort ahead of it in claim
    order. An adapter with its own ``claim`` gives no such promise, so the
    publish loop does not rely on it. Each group's rows are sorted by commit
    order and put back into the positions that group already holds in the
    batch. Rows with no group keep their positions.
    """
    positions: dict[tuple[str, str, str, bool], list[int]] = {}
    for index, message in enumerate(messages):
        group = lanes.group_key(message)
        if group is not None:
            positions.setdefault(group, []).append(index)

    ordered = list(messages)
    for indexes in positions.values():
        rows = sorted((messages[i] for i in indexes), key=commit_order_key)
        for index, row in zip(indexes, rows, strict=True):
            ordered[index] = row
    return ordered


class OutboxProcessor(BaseSubscription):
    """Subscription that publishes one database's outbox rows to one broker.

    The processor polls the outbox table for unprocessed rows and publishes
    them. It marks each row published, failed for a retry, or abandoned. Retry
    and cleanup settings come from ``[outbox.retry]`` and ``[outbox.cleanup]``
    in the domain config.

    Args:
        engine: The engine that runs this processor.
        database_provider_name: Database provider whose outbox is read.
        broker_provider_name: Broker provider that messages are published to.
        messages_per_tick: Most messages claimed per tick.
        tick_interval: Seconds between ticks.
        worker_id: Name that the lock on a claimed row records. Defaults to
            ``subscription_id``.
        is_external: Whether this processor publishes to an external broker.
        max_tick_interval: Longest wait between ticks when polls come back
            empty. The wait doubles after each empty poll, up to this value.
            A poll that finds a batch resets the wait to ``tick_interval``.
            ``None`` keeps the wait fixed at ``tick_interval``. The processor
            ignores a value below ``tick_interval`` and logs a warning.
    """

    # The outbox holds committed rows waiting to be published, and no new
    # inbound work. A drain finishes the work at hand, so the processor keeps
    # publishing during the drain window. Committed rows would otherwise wait
    # for the replacement process. Shutdown still stops the processor.
    # ``_quiescing()`` returns True once the engine shuts down, whatever
    # ``pauses_on_drain`` is.
    pauses_on_drain = False

    def __init__(
        self,
        engine: "Engine",
        database_provider_name: str,
        broker_provider_name: str,
        messages_per_tick: int = 10,
        tick_interval: float = 1,
        worker_id: str | None = None,
        is_external: bool = False,
        max_tick_interval: float | None = None,
    ) -> None:
        super().__init__(engine, messages_per_tick, tick_interval)

        # A zero ``tick_interval`` cannot double, so the wait stays 0 whatever
        # the cap.
        base = float(tick_interval)
        if max_tick_interval is None:
            cap = base
        else:
            cap = float(max_tick_interval)
            if cap < base:
                logger.warning(
                    "outbox.max_tick_interval_ignored",
                    extra={
                        "tick_interval": base,
                        "max_tick_interval": cap,
                    },
                )
        self._backoff = AdaptiveBackoff(base, cap)
        self._base_tick_interval = self._backoff.base
        self.max_tick_interval = self._backoff.cap

        self.is_external = is_external
        suffix = "-external" if is_external else ""
        self.subscription_id = f"outbox-processor-{database_provider_name}-to-{broker_provider_name}{suffix}"

        self.database_provider_name = database_provider_name
        self.broker_provider_name = broker_provider_name
        self.worker_id = worker_id or self.subscription_id

        retry_config = engine.domain.config.get("outbox", {}).get("retry", {})
        self.retry_config = {
            "max_attempts": retry_config.get("max_attempts", 3),
            "base_delay_seconds": retry_config.get("base_delay_seconds", 60),
            "max_backoff_seconds": retry_config.get("max_backoff_seconds", 3600),
            "backoff_multiplier": retry_config.get("backoff_multiplier", 2),
            "jitter": retry_config.get("jitter", True),
            "jitter_factor": retry_config.get("jitter_factor", 0.25),
        }

        cleanup_config = engine.domain.config.get("outbox", {}).get("cleanup", {})
        self.cleanup_config = {
            "published_retention_hours": cleanup_config.get(
                "published_retention_hours", 168
            ),
            "abandoned_retention_hours": cleanup_config.get(
                "abandoned_retention_hours", 720
            ),
            "cleanup_interval_ticks": cleanup_config.get(
                "cleanup_interval_ticks", 86400
            ),
            "batch_size": cleanup_config.get("batch_size", 5000),
        }

        lanes_config = engine.domain.config.get("server", {}).get("priority_lanes", {})
        self._lanes_enabled = lanes_config.get("enabled", False)
        self._lane_threshold = lanes_config.get("threshold", 0)
        self._backfill_suffix = lanes_config.get("backfill_suffix", "backfill")
        # The processor reads the lane config once, here, at the same startup at
        # which the consumers read theirs. The claim, ``process_batch`` and routing
        # use these same lanes. A row's group therefore matches the lane it
        # publishes to, and the running consumers read that lane. A later config
        # change takes effect on restart, for both sides together.
        self._lanes = OutboxLanes.from_config(engine.domain.config)

        # Without external brokers, every row's ``target_broker`` is None, and a
        # filter on the broker name would skip every row.
        external_brokers = engine.domain.config.get("outbox", {}).get(
            "external_brokers", []
        )
        self._filter_by_broker = bool(external_brokers) or is_external

        self.tick_count = 0

        # ``initialize()`` replaces ``subscriber_name`` with the Outbox aggregate
        # name. The base subscription lifecycle logs ``subscriber_name`` before
        # ``initialize()`` runs, so until then it holds the stable
        # ``subscription_id``. The attribute stays the ``str`` that the base class
        # declares.
        self.subscriber_name: str = self.subscription_id
        self.broker: Broker | None = None
        self.outbox_repo: OutboxRepository | None = None

    @override
    async def initialize(self) -> None:
        """Find the broker and the outbox repository in the domain.

        Raises:
            ValueError: If the domain has no broker or no outbox repository for
                the configured provider names.
        """
        logger.debug(
            "outbox.initializing",
            extra={
                "database_provider": self.database_provider_name,
                "broker_provider": self.broker_provider_name,
            },
        )

        if self.broker_provider_name not in self.engine.domain.brokers:
            raise ValueError(
                f"Broker provider '{self.broker_provider_name}' not configured in domain"
            )

        self.broker = self.engine.domain.brokers[self.broker_provider_name]
        logger.debug(
            "outbox.broker_selected",
            extra={"broker": type(self.broker._adapter).__name__},
        )

        self.outbox_repo = self.engine.domain._get_outbox_repo(
            self.database_provider_name
        )

        if not self.outbox_repo:
            raise ValueError(
                f"Outbox repository for database provider '{self.database_provider_name}' not found in domain"
            )

        logger.debug(
            "outbox.repo_selected", extra={"repo": self.outbox_repo.__class__.__name__}
        )

        self.subscriber_name = self.outbox_repo.meta_.part_of.__name__

        logger.debug(
            "outbox.initialized",
            extra={
                "database_provider": self.database_provider_name,
                "broker_provider": self.broker_provider_name,
            },
        )

    @override
    async def get_next_batch_of_messages(self) -> list[Outbox]:
        """Claim the next batch atomically, each row marked ``PROCESSING`` and locked to this worker."""
        if not self.outbox_repo:
            logger.warning("Outbox repository not available")
            return []

        # The claim is blocking database I/O, so it runs in a worker thread off
        # the event loop. ``claim_batch`` selects and locks the rows in one
        # step, so processing needs no per-message claim.
        target_broker = self.broker_provider_name if self._filter_by_broker else None
        messages = await asyncio.to_thread(
            self.outbox_repo.claim_batch,
            self.worker_id,
            self.messages_per_tick,
            target_broker,
            lanes=self._lanes,
        )
        if messages:
            logger.debug(
                "outbox.batch_fetched",
                extra={"count": len(messages)},
            )
        else:
            pass

        return messages

    @override
    async def process_batch(self, messages: list[Outbox]) -> int:
        """Publish a batch of claimed outbox messages, each in its own transaction.

        Rows of one partition key's group (see :class:`OutboxLanes`) are
        published in commit order, whatever their priority. When one of them
        fails to publish, the later rows of its group in this batch are not
        published: each is released back to ``PENDING`` with its
        ``retry_count`` and ``next_retry_at`` unchanged, so it waits for the
        failed row.

        Returns:
            The number of messages published.
        """
        tracer = get_tracer(self.engine.domain)
        with tracer.start_as_current_span(
            "protean.outbox.process",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.outbox.batch_size", len(messages))
            span.set_attribute("protean.outbox.processor_id", self.subscription_id)
            span.set_attribute("protean.outbox.is_external", self.is_external)

            _set_uniform_batch_ids(span, messages)

            successful_count = 0
            released_count = 0

            lanes = self._lanes
            failed_groups: set[tuple[str, str, str, bool]] = set()

            for message in _in_group_commit_order(messages, lanes):
                group = lanes.group_key(message)
                if group is not None and group in failed_groups:
                    if self._release_message(message):
                        released_count += 1
                    continue

                success = await self._process_single_message(message)
                if success:
                    successful_count += 1
                elif group is not None:
                    failed_groups.add(group)
                # Let other tasks on the event loop run between messages.
                await asyncio.sleep(0)

            span.set_attribute("protean.outbox.successful_count", successful_count)

            if len(messages) > 0:
                failed = len(messages) - successful_count - released_count
                logger.info(
                    "outbox.batch_completed",
                    extra={
                        "total": len(messages),
                        "successful": successful_count,
                        "failed": failed,
                        "released": released_count,
                    },
                )
            return successful_count

    def _release_message(self, message: Outbox) -> bool:
        """Give a claimed row back unpublished.

        The row then waits behind an earlier row of its group that failed in the
        same batch. The method releases the row only under three conditions: it is
        ``PROCESSING``, this worker holds its lock, and its version is the one this
        worker's claim gave it. Returns whether the row was released. A row that was
        not released stays as it is. It is under another worker's claim,
        ``PROCESSING`` until its lock expires and then claimable again, or in a
        status other than ``PROCESSING``.
        """
        assert self.outbox_repo is not None, "Outbox repository not initialized"
        try:
            with UnitOfWork():
                fresh = self.outbox_repo.get(message.id)
                if (
                    not _still_claimed(fresh, message)
                    or fresh.locked_by != self.worker_id
                    or not fresh.release()
                ):
                    return False
                self.outbox_repo.add(fresh)
        except ExpectedVersionError:
            _log_claim_taken_over(message)
            return False
        # A failed release must not abort the batch. The row's lock expires,
        # and the row becomes claimable again.
        except Exception:
            logger.exception(
                "outbox.release_failed",
                extra={"message_id": message.message_id[:8]},
            )
            return False
        return True

    @override
    async def tick(self) -> bool:
        """Process one batch, adapt the polling interval, and run cleanup when it is due.

        The interval doubles after each empty poll, up to ``max_tick_interval``.
        A poll that finds a batch resets it to the base interval.
        """
        messages = await self.get_next_batch_of_messages()
        if messages:
            self.tick_interval = self._backoff.on_activity()
            await self.process_batch(messages)
        else:
            self.tick_interval = self._backoff.on_idle()

        self.tick_count += 1
        # A ``cleanup_interval_ticks`` above the cap is too long at fast tick rates.
        cleanup_check_interval = min(
            self.cleanup_config["cleanup_interval_ticks"], 10000
        )
        if self.tick_count >= cleanup_check_interval:
            await self._perform_cleanup()
            self.tick_count = 0

        return bool(messages)

    async def _perform_cleanup(self) -> None:
        if not self.outbox_repo:
            return

        # Cleanup is a bulk infrastructure delete with no cross-aggregate
        # atomicity to preserve, so it runs outside a Unit of Work. ``delete_top``
        # then commits each batch in its own session. Batching exists to avoid
        # one oversized transaction across every batch.
        try:
            cleanup_result = self.outbox_repo.cleanup_old_messages(
                published_retention_hours=self.cleanup_config[
                    "published_retention_hours"
                ],
                abandoned_retention_hours=self.cleanup_config[
                    "abandoned_retention_hours"
                ],
                batch_size=self.cleanup_config["batch_size"],
            )

            if cleanup_result["total"] > 0:
                logger.info(
                    "outbox.cleanup_completed",
                    extra={
                        "total": cleanup_result["total"],
                        "published": cleanup_result["published"],
                        "abandoned": cleanup_result["abandoned"],
                        "discarded": cleanup_result["discarded"],
                    },
                )

        except Exception:  # A failed cleanup must not stop the outbox processor.
            logger.exception("outbox.cleanup_failed")

    async def _process_single_message(self, message: Outbox) -> bool:
        """Process a single outbox message atomically.

        This method handles the complete lifecycle of a message within a single
        transaction to ensure atomicity and consistency across multiple processors.

        Returns:
            True when the broker accepted the message, this worker committed the
            row as published, and the trace record did not raise. False in every
            other case, including a broker accept followed by a lost claim or by a
            trace record that raised.
        """
        assert self.outbox_repo is not None, "Outbox repository not initialized"
        assert self.broker is not None, "Broker not initialized"

        if _abandon_invalid_partition_key(self, self.outbox_repo, message):
            return False

        stream_category, message_type = _outbox_labels(message)

        tracer = get_tracer(self.engine.domain)
        with tracer.start_as_current_span(
            "protean.outbox.publish",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            _set_publish_span_attributes(
                self, span, message, stream_category, message_type
            )

            try:
                # Publish before opening a UnitOfWork. Publishing is network I/O.
                # A transaction held open across the await would let another
                # coroutine on the event-loop thread share and corrupt this
                # thread-scoped session. ADR-0027 also forbids external I/O inside
                # a UnitOfWork. ``OutboxRepository.claim_batch`` already claimed
                # the row atomically. Publishing needs only the row's data and
                # metadata, which are already loaded.
                publish_success, publish_error = await self._publish_message(message)

                marked = _record_publish_outcome(
                    self,
                    self.outbox_repo,
                    message,
                    span,
                    publish_success,
                    publish_error,
                    stream_category,
                    message_type,
                )
                if marked is None:
                    # Another worker holds the row now, and nothing was written.
                    return False
                marked_id, marked_status = marked

                # ``outbox_trace`` records the terminal mark for trace validation.
                # The record follows the UnitOfWork commit. It therefore holds a
                # persisted transition, never an intent that could roll back. One
                # record covers both branches: published, or failed or abandoned.
                # Two other paths re-mark a row outside the modeled protocol path:
                # the abandon of an invalid partition key, and the error-recovery
                # fallback. Like crash and lock_expire, they emit no record.
                outbox_trace.record(
                    action="mark",
                    worker=self.worker_id,
                    message=marked_id,
                    outcome=marked_status,
                )
                return publish_success

            # ``_save_processing_error`` marks the row failed only while this
            # worker's claim still holds, and leaves the row unchanged otherwise.
            except Exception as exc:
                set_span_error(span, exc)
                logger.exception(
                    "outbox.processing_error",
                    extra={"message_id": message.message_id[:8]},
                )
                # An error inside ``_record_publish_outcome`` has rolled its
                # UnitOfWork back. An error from ``outbox_trace.record`` comes after
                # the commit. The error state goes into a new transaction either way.

                _save_processing_error(self, self.outbox_repo, message, exc)
                return False

    async def _publish_message(self, message: Outbox) -> tuple[bool, Exception | None]:
        """Publish one row's message to the broker.

        Returns:
            ``(True, None)`` on success, or ``(False, error)`` when publishing raises.
        """
        assert self.broker is not None, "Broker not initialized"

        try:
            msg = Message(
                data=message.data,
                metadata=message.metadata_,
            )

            # An external processor strips the internal-only metadata fields from
            # the envelope.
            message_dict = msg.to_external_dict() if self.is_external else msg.to_dict()

            stream_category = (
                message.metadata_.domain.stream_category
                if message.metadata_.domain
                else None
            )

            # Partition-per-key routing follows ADR-0028. It applies to internal
            # processors only. Registration, in
            # ``validate_sequential_by_capabilities``, gates ``sequential_by`` on
            # the internal outbox broker's capability. Routing must therefore
            # depend on that same broker. The ``not self.is_external`` check keeps
            # routing in line with what registration validated. External streams
            # that nobody opted into stay unpartitioned. Under a broker without
            # STREAM_PARTITIONING, such as inline, the row still carries the key.
            # Routing then keeps the base category. Routing runs before the
            # backfill suffix. A low-priority partitioned row therefore becomes
            # ``{category}:{key}:{backfill_suffix}``. A key cannot contain a
            # colon, so the segment count stays unambiguous.
            if (
                not self.is_external
                and stream_category
                and message.partition_key
                and BrokerCapabilities.STREAM_PARTITIONING in self.broker.capabilities
            ):
                # ``_record_partition`` adds the key to the per-category partition
                # index. The SADD it runs is idempotent. The partitioned consumer
                # finds partitions from this index alone, with no keyspace scan
                # (ADR-0028 decision 7). The call is inside the publish ``try`` on
                # purpose. When the index write fails, the whole publish fails. The
                # row then stays PENDING for a retry. No message reaches a
                # partition stream that is missing from the index. The consumer
                # would never find such a stream. The processor keeps no
                # per-process cache of recorded keys. The consumer removes cold
                # keys from the index. A cached entry could skip re-adding a
                # removed key that is published again. The consumer would then
                # never find that key's stream.
                self.broker._record_partition(stream_category, message.partition_key)
                stream_category = f"{stream_category}:{message.partition_key}"

            # Priority lanes only apply to internal processors.
            if (
                not self.is_external
                and stream_category
                and self._lanes.is_backfill(message.target_broker, message.priority)
            ):
                stream_category = f"{stream_category}:{self._backfill_suffix}"

            # ``stream_category`` is ``None`` for a message without domain
            # metadata. A publish to a ``None`` stream is intended, tested
            # behaviour. ``Broker.publish`` types ``stream`` as ``str``. Its body
            # cannot accept ``None``. The cast keeps the tested runtime
            # behaviour.
            broker_message_id = self.broker.publish(
                cast(str, stream_category), message_dict
            )

            logger.debug(
                "outbox.broker_published",
                extra={
                    "message_id": message.message_id[:8],
                    "broker_message_id": str(broker_message_id),
                },
            )
            # Trace-validation seam, inactive by default, for the spec's Publish
            # success branch: the broker received the message.
            outbox_trace.record(
                action="publish",
                worker=self.worker_id,
                message=str(message.id),
                outcome="ok",
            )
            return True, None

        # Any broker error is a failed publish that the caller records.
        except Exception as exc:
            logger.exception(
                "outbox.broker_publish_failed",
                extra={"message_id": message.message_id[:8]},
            )
            # Trace-validation seam for the spec's Publish failure branch: the
            # publish attempt did not reach the broker.
            outbox_trace.record(
                action="publish",
                worker=self.worker_id,
                message=str(message.id),
                outcome="fail",
            )
            return False, exc

    @override
    async def cleanup(self) -> None:
        """Log the database and broker providers when the processor shuts down."""
        logger.debug(
            "outbox.cleanup",
            extra={
                "database_provider": self.database_provider_name,
                "broker_provider": self.broker_provider_name,
            },
        )

    def _mark_message_failed(self, message: Outbox, error: Exception | None) -> None:
        """Mark the row failed with the configured retry settings."""
        # ``mark_failed`` needs a concrete exception. A publish can fail without
        # raising one, so ``None`` becomes a generic error.
        if error is None:
            error = Exception("Unknown publish error")
        message.mark_failed(
            error,
            base_delay_seconds=self.retry_config["base_delay_seconds"],
            max_retries=self.retry_config["max_attempts"],
            now=self.engine.domain.clock.now(),
        )

        stream_category: str = (
            message.metadata_.domain.stream_category
            if message.metadata_
            and message.metadata_.domain
            and message.metadata_.domain.stream_category
            else "unknown"
        )
        message_type: str = (
            message.metadata_.headers.type
            if message.metadata_
            and message.metadata_.headers
            and message.metadata_.headers.type
            else "unknown"
        )
        trace_event = "outbox.external_failed" if self.is_external else "outbox.failed"
        self.engine.emitter.emit(
            event=trace_event,
            stream=stream_category,
            message_id=message.message_id,
            message_type=message_type,
            status="error",
            error=str(error),
            metadata={"retry_count": getattr(message, "retry_count", 0)},
            worker_id=self.subscription_id,
            correlation_id=message.correlation_id,
            causation_id=message.causation_id,
        )


def _set_uniform_batch_ids(span: Any, messages: list[Outbox]) -> None:
    """Tag the batch span with the correlation and causation ids its messages share."""
    correlation_ids = {msg.correlation_id for msg in messages if msg.correlation_id}
    causation_ids = {msg.causation_id for msg in messages if msg.causation_id}

    if len(correlation_ids) == 1:
        span.set_attribute("protean.correlation_id", next(iter(correlation_ids)))
    if len(causation_ids) == 1:
        span.set_attribute("protean.causation_id", next(iter(causation_ids)))


def _abandon_invalid_partition_key(
    processor: OutboxProcessor, outbox_repo: OutboxRepository, message: Outbox
) -> bool:
    """Abandon a row whose partition key the broker cannot route.

    Returns whether the row was rejected. A rejected row is not published,
    whether or not the abandon itself was saved.
    """
    assert processor.broker is not None, "Broker not initialized"

    # This check is the backstop of ADR-0028 decision 3. Record creation
    # validates partition keys, so an invalid key here belongs to a corrupt or
    # legacy row. The key matters only when the broker partitions. Routing
    # ignores it otherwise. Under a partitioning broker, the processor abandons
    # the row at once. Abandoned is a terminal status, so the row does not
    # retry forever. The abandoned row keeps its key. It holds back that key's
    # later rows until an operator retries or discards it. Rows with other
    # keys keep publishing.
    #
    # The check tests ``is None`` and never truthiness. ``None`` is the
    # legitimate value for a non-partitioned category and skips validation. An
    # empty string is never legitimate. ``invalid_partition_key_reason``
    # blocks it at creation, and the check below must still catch it.
    if (
        message.partition_key is None
        or BrokerCapabilities.STREAM_PARTITIONING not in processor.broker.capabilities
    ):
        return False
    reason = invalid_partition_key_reason(
        message.partition_key, processor._backfill_suffix
    )
    if not reason:
        return False
    # ``get`` raises when cleanup deleted the row after the claim. The handler
    # below reports that row rejected. The row then cannot abort the rest of
    # the batch in ``process_batch`` and slow the poll loop. Another worker may
    # claim the row before the read, or between the read and the save. The
    # function leaves that row to the other worker and also reports it rejected.
    try:
        with UnitOfWork():
            fresh = outbox_repo.get(message.id)
            if not _still_claimed(fresh, message):
                return True
            fresh.mark_abandoned(
                f"Invalid partition key: {reason}",
                cause="Invalid partition key",
            )
            outbox_repo.add(fresh)
    except ExpectedVersionError:
        _log_claim_taken_over(message)
        return True
    # A failed abandon must not abort the batch. The row is retried.
    except Exception:
        logger.exception(
            "outbox.invalid_partition_key_abandon_failed",
            extra={"message_id": message.message_id[:8]},
        )
        return True
    logger.warning(
        "outbox.invalid_partition_key",
        extra={
            "message_id": message.message_id[:8],
            "partition_key": message.partition_key,
            "reason": reason,
        },
    )
    return True


def _outbox_labels(message: Outbox) -> tuple[str, str]:
    """Return the row's stream category and message type, or ``"unknown"`` for each."""
    stream_category: str = (
        message.metadata_.domain.stream_category
        if message.metadata_
        and message.metadata_.domain
        and message.metadata_.domain.stream_category
        else "unknown"
    )
    message_type: str = (
        message.metadata_.headers.type
        if message.metadata_
        and message.metadata_.headers
        and message.metadata_.headers.type
        else "unknown"
    )
    return stream_category, message_type


def _set_publish_span_attributes(
    processor: OutboxProcessor,
    span: Any,
    message: Outbox,
    stream_category: str,
    message_type: str,
) -> None:
    """Tag the publish span with the row's identity and the processor's."""
    span.set_attribute("protean.outbox.message_id", message.message_id)
    span.set_attribute("protean.outbox.stream_category", stream_category)
    span.set_attribute("protean.outbox.message_type", message_type)
    span.set_attribute("protean.outbox.is_external", processor.is_external)
    span.set_attribute("protean.outbox.processor_id", processor.subscription_id)
    if message.correlation_id:
        span.set_attribute("protean.correlation_id", message.correlation_id)
    if message.causation_id:
        span.set_attribute("protean.causation_id", message.causation_id)


def _record_publish_outcome(
    processor: OutboxProcessor,
    outbox_repo: OutboxRepository,
    message: Outbox,
    span: Any,
    publish_success: bool,
    publish_error: Exception | None,
    stream_category: str,
    message_type: str,
) -> tuple[str, str] | None:
    """Mark the row published, failed or abandoned, and commit it.

    The row is marked failed only while it has the version this worker's
    claim gave ``message``. In either branch, a save is refused when another
    worker claimed the row between the read and the save.

    Returns the row's id and the status it was committed with, or ``None``
    when another worker claimed the row since this worker did and nothing
    was written.
    """
    try:
        # Record the outcome in a short transaction (no await inside).
        with UnitOfWork():
            # Re-fetch to bind the row to this UoW and read its current
            # persisted state before transitioning it.
            fresh = outbox_repo.get(message.id)

            metrics = get_domain_metrics(processor.engine.domain)
            if publish_success:
                _mark_published(
                    processor, fresh, metrics, stream_category, message_type
                )
            elif _still_claimed(fresh, message):
                _mark_publish_failed(processor, fresh, metrics, span, publish_error)
            else:
                return None

            outbox_repo.add(fresh)

            # Capture the terminal status inside the UoW, while the session is
            # live, for the trace emit after commit: reading it post-commit
            # could touch an expired attribute on a closed session, and the
            # record() argument is evaluated even when the recorder is inactive.
            marked_id = str(fresh.id)
            marked_status = fresh.status
    except ExpectedVersionError:
        # Another worker claimed the row between the read and the save.
        _log_claim_taken_over(message)
        return None
    return marked_id, marked_status


def _mark_publish_failed(
    processor: OutboxProcessor,
    message: Outbox,
    metrics: Any,
    span: Any,
    publish_error: Exception | None,
) -> None:
    """Mark the row failed after a failed publish, and record its metrics."""
    processor._mark_message_failed(message, publish_error)
    logger.warning(
        "outbox.publish_failed",
        extra={
            "message_id": message.message_id[:8],
            "error_type": type(publish_error).__name__ if publish_error else None,
            "error": str(publish_error) if publish_error else None,
        },
    )
    metrics.outbox_failed.add(1)
    if publish_error is not None:
        set_span_error(span, publish_error)


def _mark_published(
    processor: OutboxProcessor,
    message: Outbox,
    metrics: Any,
    stream_category: str,
    message_type: str,
) -> None:
    """Mark the row published, record its metrics and emit the published event."""
    # One clock reading drives both the published-at
    # timestamp and the latency measurement below.
    now = processor.engine.domain.clock.now()
    message.mark_published(now=now)
    logger.debug(
        "outbox.message_published",
        extra={
            "stream": message.stream_name,
            "message_id": message.message_id[:8],
        },
    )

    metrics.outbox_published.add(1)
    if hasattr(message, "created_at") and message.created_at:
        created = ensure_utc_aware(message.created_at)
        latency_s = (now - created).total_seconds()
        if latency_s >= 0:
            metrics.outbox_latency.record(latency_s)

    trace_event = (
        "outbox.external_published" if processor.is_external else "outbox.published"
    )
    processor.engine.emitter.emit(
        event=trace_event,
        stream=stream_category,
        message_id=message.message_id,
        message_type=message_type,
        payload=message.data,
        worker_id=processor.subscription_id,
        correlation_id=message.correlation_id,
        causation_id=message.causation_id,
    )


def _save_processing_error(
    processor: OutboxProcessor,
    outbox_repo: OutboxRepository,
    message: Outbox,
    exc: Exception,
) -> None:
    """Mark the row failed in a fresh transaction after an unexpected error.

    A row written since this worker's claim is left unchanged. That is a row
    another worker claimed, or one whose outcome this worker already saved.
    """
    try:
        with UnitOfWork():
            # Reload message to get fresh state (in case transaction rolled back)
            fresh_message = outbox_repo.get(message.id)
            if fresh_message and _still_claimed(fresh_message, message):
                processor._mark_message_failed(fresh_message, exc)
                outbox_repo.add(fresh_message)
    except ExpectedVersionError:
        _log_claim_taken_over(message)
    # The next claim retries the row after its lock expires.
    except Exception:
        logger.exception(
            "outbox.status_save_failed",
            extra={"message_id": message.message_id[:8]},
        )
