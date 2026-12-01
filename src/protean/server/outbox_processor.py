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
    """Log that the row was written after this worker claimed ``message``,
    most often by another worker's claim."""
    logger.warning(
        "outbox.message_already_claimed",
        extra={"message_id": message.message_id[:8]},
    )


def _still_claimed(fresh: Outbox, claimed: Outbox) -> bool:
    """Whether ``fresh``, the row as read now, still has the version this
    worker's claim gave ``claimed``. Logs ``outbox.message_already_claimed``
    when it does not.

    Every claim and every save advances the row's version, so a different
    version means the row was written after this worker's claim: claimed by
    another worker, or saved by anyone, this worker included.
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
    """
    Processes outbox messages by publishing them to a broker.

    OutboxProcessor polls the outbox table for unprocessed messages and publishes
    them to the configured broker. It handles message lifecycle status updates
    and provides retry mechanisms for failed messages.
    """

    # The outbox holds already-committed rows waiting to be published, not new
    # inbound work. Draining means "finish what you have", so keep flushing the
    # outbox during the drain window instead of freezing committed rows until
    # the replacement process starts. Shutdown still stops it: _quiescing()
    # returns True once the engine is shutting down, whatever pauses_on_drain is.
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
        """Create a processor that publishes one database's outbox to one broker.

        Retry and cleanup settings come from ``[outbox.retry]`` and
        ``[outbox.cleanup]`` in the domain config.

        Args:
            engine: The engine that runs this processor.
            database_provider_name: Database provider whose outbox is read.
            broker_provider_name: Broker provider that messages are published to.
            messages_per_tick: Most messages claimed per tick.
            tick_interval: Seconds between ticks.
            worker_id: Name this processor locks rows under. Defaults to
                ``subscription_id``.
            is_external: Whether this processor publishes to an external broker.
            max_tick_interval: Longest wait between ticks when polls come back
                empty. The wait doubles after each empty poll up to this value
                and drops back to ``tick_interval`` when a batch is found.
                ``None`` keeps the wait fixed at ``tick_interval``. A value
                below ``tick_interval`` is ignored with a warning.
        """
        # Initialize parent class - use dummy handler to satisfy BaseSubscription requirements
        super().__init__(engine, messages_per_tick, tick_interval)

        # Adaptive polling backoff: the wait doubles on empty polls and drops
        # back to ``tick_interval`` when a batch is found. When
        # ``max_tick_interval`` is ``None`` or at/below the base, the wait
        # stays at ``tick_interval``. A zero ``tick_interval`` cannot double,
        # so it stays 0 whatever the cap.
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

        # Load retry configuration from domain config
        retry_config = engine.domain.config.get("outbox", {}).get("retry", {})
        self.retry_config = {
            "max_attempts": retry_config.get("max_attempts", 3),
            "base_delay_seconds": retry_config.get("base_delay_seconds", 60),
            "max_backoff_seconds": retry_config.get("max_backoff_seconds", 3600),
            "backoff_multiplier": retry_config.get("backoff_multiplier", 2),
            "jitter": retry_config.get("jitter", True),
            "jitter_factor": retry_config.get("jitter_factor", 0.25),
        }

        # Load cleanup configuration from domain config
        cleanup_config = engine.domain.config.get("outbox", {}).get("cleanup", {})
        self.cleanup_config = {
            "published_retention_hours": cleanup_config.get(
                "published_retention_hours", 168
            ),  # 7 days
            "abandoned_retention_hours": cleanup_config.get(
                "abandoned_retention_hours", 720
            ),  # 30 days
            "cleanup_interval_ticks": cleanup_config.get(
                "cleanup_interval_ticks", 86400
            ),
            "batch_size": cleanup_config.get("batch_size", 5000),
        }

        # Load priority lanes configuration
        lanes_config = engine.domain.config.get("server", {}).get("priority_lanes", {})
        self._lanes_enabled = lanes_config.get("enabled", False)
        self._lane_threshold = lanes_config.get("threshold", 0)
        self._backfill_suffix = lanes_config.get("backfill_suffix", "backfill")
        # Read once, at the same startup the consumers read their lane config
        # at. The claim, ``process_batch`` and routing all use this one split,
        # so a row is grouped by the lane it publishes to and the running
        # consumers read that lane. A later config change takes effect on
        # restart, for both sides together.
        self._lanes = OutboxLanes.from_config(engine.domain.config)

        # Filter outbox rows by target_broker when external brokers are
        # configured.  Without external brokers the field is always None
        # and we must NOT filter (backward compatibility).
        external_brokers = engine.domain.config.get("outbox", {}).get(
            "external_brokers", []
        )
        self._filter_by_broker = bool(external_brokers) or is_external

        self.tick_count = 0

        # ``subscriber_name`` is refined to the Outbox aggregate name in
        # ``initialize()``; until then the base subscription lifecycle (which
        # logs it before ``initialize()`` runs) reads this stable identifier,
        # keeping the attribute a ``str`` as the base class declares.
        self.subscriber_name: str = self.subscription_id
        self.broker: Broker | None = None
        self.outbox_repo: OutboxRepository | None = None

    @override
    async def initialize(self) -> None:
        """
        Perform initialization specific to outbox processing.

        This method initializes the broker connection and outbox repository.
        """
        logger.debug(
            "outbox.initializing",
            extra={
                "database_provider": self.database_provider_name,
                "broker_provider": self.broker_provider_name,
            },
        )

        # Get the broker for this provider
        if self.broker_provider_name not in self.engine.domain.brokers:
            raise ValueError(
                f"Broker provider '{self.broker_provider_name}' not configured in domain"
            )

        self.broker = self.engine.domain.brokers[self.broker_provider_name]
        logger.debug(
            "outbox.broker_selected",
            extra={"broker": type(self.broker._adapter).__name__},
        )

        # Get the outbox repository for this database provider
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

        # Set the subscriber to the custom Outbox aggregate name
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
        """
        Atomically claim the next batch of outbox messages for processing.

        Returns:
            List[Outbox]: The claimed batch of messages, already marked
            ``PROCESSING`` and locked to this worker.
        """
        if not self.outbox_repo:
            logger.warning("Outbox repository not available")
            return []

        # Run the claim in a thread pool to avoid blocking the event loop.
        # ``claim_batch`` selects and locks the rows atomically, so no separate
        # per-message claim is needed during processing.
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
            pass  # No logging needed for empty batches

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
                # Yield control after each message for better interleaving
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
        """Give a claimed row back unpublished, so it waits for an earlier row
        of its group that failed in the same batch.

        Only a row still ``PROCESSING`` under this worker's lock, at the
        version this worker's claim gave it, is released. Returns whether the
        row was released. If it was not, the row stays as it is: under another
        worker's claim, ``PROCESSING`` until its lock expires and is then
        claimable again, or in a status other than ``PROCESSING``.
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
        # a failed release must not abort the batch; logged, the lock expires
        except Exception:
            logger.exception(
                "outbox.release_failed",
                extra={"message_id": message.message_id[:8]},
            )
            return False
        return True

    @override
    async def tick(self) -> bool:
        """
        Override base tick method to add periodic cleanup and adaptive backoff.

        Processes messages, periodically performs cleanup of old messages, and
        adapts the polling interval based on whether the last poll returned
        any work — doubling on empty polls (up to ``max_tick_interval``) and
        resetting to the base interval whenever a non-empty batch is fetched.
        """
        messages = await self.get_next_batch_of_messages()
        if messages:
            self.tick_interval = self._backoff.on_activity()
            await self.process_batch(messages)
        else:
            self.tick_interval = self._backoff.on_idle()

        # Increment tick counter and check if cleanup is due
        self.tick_count += 1
        # Adjust cleanup interval for continuous processing
        # (cleanup_interval_ticks is too high for fast ticking)
        cleanup_check_interval = min(
            self.cleanup_config["cleanup_interval_ticks"], 10000
        )
        if self.tick_count >= cleanup_check_interval:
            await self._perform_cleanup()
            self.tick_count = 0  # Reset counter

        return bool(messages)

    async def _perform_cleanup(self) -> None:
        """
        Perform cleanup of old outbox messages using configured retention periods.
        """
        if not self.outbox_repo:
            return

        # Cleanup is a bulk infrastructure delete with no cross-aggregate
        # atomicity to preserve, so it runs outside a Unit of Work. That lets
        # ``delete_top`` commit each batch in its own standalone session
        # instead of accumulating a single oversized transaction across every
        # batch, which is the purpose of batching.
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

        except Exception:  # a failed cleanup must not stop the outbox processor; logged
            logger.exception("outbox.cleanup_failed")

    async def _process_single_message(self, message: Outbox) -> bool:
        """
        Process a single outbox message atomically.

        This method handles the complete lifecycle of a message within a single
        transaction to ensure atomicity and consistency across multiple processors.

        Args:
            message (Outbox): The outbox message to process.

        Returns:
            bool: True if message was processed successfully, False otherwise.
        """
        # Start processing single message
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
                # Publish to the broker BEFORE opening a UnitOfWork. Publishing is
                # network I/O; holding a transaction open across the await would let
                # another coroutine on the event-loop thread share and corrupt this
                # thread-scoped session, and ADR-0027 says to do no external
                # I/O inside a UoW. The message was already claimed atomically when
                # the batch was fetched (see ``OutboxRepository.claim_batch``), and
                # publishing needs only the row's data/metadata, already loaded.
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

                # Trace-validation seam: the terminal mark, emitted only after the
                # UnitOfWork has durably committed, so the recorded status is a
                # persisted transition and not an intent that could roll back. One
                # record covers both branches (published, or failed/abandoned). The
                # partition-key backstop abandon and the error-recovery fallback
                # re-mark a row outside the modeled protocol path, so (like crash and
                # lock_expire) they are not emitted.
                outbox_trace.record(
                    action="mark",
                    worker=self.worker_id,
                    message=marked_id,
                    outcome=marked_status,
                )
                return publish_success

            # any publish failure marks the row failed; logged with traceback
            except Exception as exc:
                set_span_error(span, exc)
                logger.exception(
                    "outbox.processing_error",
                    extra={"message_id": message.message_id[:8]},
                )
                # Transaction automatically rolls back on exception

                _save_processing_error(self, self.outbox_repo, message, exc)
                return False

    async def _publish_message(self, message: Outbox) -> tuple[bool, Exception | None]:
        """
        Publish a single outbox message to the broker.

        Reconstructs a Message object from the outbox record and publishes
        it with the standard structure (data and metadata).

        Args:
            message (Outbox): The outbox message to publish.

        Returns:
            tuple[bool, Exception | None]: (success, error) - True and None if successful, False and exception if failed.
        """
        assert self.broker is not None, "Broker not initialized"

        try:
            # Reconstruct the Message object from outbox record
            # The outbox already contains the proper data and metadata fields
            msg = Message(
                data=message.data,
                metadata=message.metadata_,
            )

            # Convert to dict for publishing.  External processors strip
            # internal-only metadata fields from the envelope.
            message_dict = msg.to_external_dict() if self.is_external else msg.to_dict()

            # Publish the standardized message structure to broker
            stream_category = (
                message.metadata_.domain.stream_category
                if message.metadata_.domain
                else None
            )

            # Partition-per-key routing (ADR-0028). Internal processors only:
            # registration (``validate_sequential_by_capabilities``) gates
            # ``sequential_by`` on the internal outbox broker's capability, so
            # routing must key off that same broker. Gating on
            # ``not self.is_external`` here keeps routing symmetric with what was
            # validated instead of partitioning external streams no one opted
            # into. Gated on the broker advertising STREAM_PARTITIONING: under a
            # non-partitioning broker (e.g. inline) the row still carries the key
            # but routing is a no-op to the base category, matching "inline =
            # no-op". Applied before the backfill suffix so a low-priority
            # partitioned row composes as ``{category}:{key}:{backfill_suffix}``
            # (keys can't contain a colon, so the segment count stays
            # unambiguous).
            if (
                not self.is_external
                and stream_category
                and message.partition_key
                and BrokerCapabilities.STREAM_PARTITIONING in self.broker.capabilities
            ):
                # Record the key in the per-category partition index (an
                # idempotent SADD) so the partitioned consumer can discover it —
                # the consumer discovers partitions from this index alone, no
                # keyspace scan (ADR-0028 decision 7) — then route to the
                # partition stream. This is inside the publish try on purpose: if
                # the index write fails the whole publish fails and the row stays
                # PENDING to retry, so a message can never land on a partition
                # stream that is missing from the index (which the consumer would
                # never discover). No per-process cache: the consumer reaps cold
                # keys from the index, so a cached "already recorded" belief could
                # skip re-adding a reaped-then-republished key and strand it.
                self.broker._record_partition(stream_category, message.partition_key)
                stream_category = f"{stream_category}:{message.partition_key}"

            # Priority lanes only apply to internal processors.
            if (
                not self.is_external
                and stream_category
                and self._lanes.is_backfill(message.target_broker, message.priority)
            ):
                stream_category = f"{stream_category}:{self._backfill_suffix}"

            # ``stream_category`` may legitimately be ``None`` here (message
            # without domain metadata); publishing to a ``None`` stream is
            # intended, tested behavior. ``Broker.publish`` is typed
            # ``stream: str`` and its body cannot accept ``None``; whether a
            # None-stream publish is truly valid is queued for maintainer review
            # (item [11]). Cast preserves the exact tested runtime behavior.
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
            # Trace-validation seam (inactive by default): the broker received the
            # message — the spec's Publish success branch.
            outbox_trace.record(
                action="publish",
                worker=self.worker_id,
                message=str(message.id),
                outcome="ok",
            )
            return True, None

        # any broker error is a failed publish, returned to the caller; logged
        except Exception as exc:
            logger.exception(
                "outbox.broker_publish_failed",
                extra={"message_id": message.message_id[:8]},
            )
            # Trace-validation seam: the publish attempt did not reach the broker —
            # the spec's Publish failure branch.
            outbox_trace.record(
                action="publish",
                worker=self.worker_id,
                message=str(message.id),
                outcome="fail",
            )
            return False, exc

    @override
    async def cleanup(self) -> None:
        """
        Perform cleanup tasks during shutdown.

        This method handles any necessary cleanup when the processor is shutting down.
        """
        logger.debug(
            "outbox.cleanup",
            extra={
                "database_provider": self.database_provider_name,
                "broker_provider": self.broker_provider_name,
            },
        )
        # Any cleanup specific to outbox processor can be added here

    def _mark_message_failed(self, message: Outbox, error: Exception | None) -> None:
        """
        Mark message as failed using configured retry parameters.

        Args:
            message (Outbox): The message to mark as failed.
            error (Exception | None): The error that occurred during processing.
                A missing error is normalized to a generic ``Exception`` so the
                failure is still recorded.
        """
        # ``mark_failed`` requires a concrete exception to record. Callers may
        # pass ``None`` when the publish failed without surfacing an exception,
        # so normalize it to a generic error rather than crashing.
        if error is None:
            error = Exception("Unknown publish error")
        # Use configured retry parameters
        message.mark_failed(
            error,
            base_delay_seconds=self.retry_config["base_delay_seconds"],
            max_retries=self.retry_config["max_attempts"],
            now=self.engine.domain.clock.now(),
        )

        # Emit trace event — distinguish internal from external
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
    # Propagate correlation/causation IDs only when uniform across the batch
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

    # Backstop (ADR-0028 decision 3): partition keys are validated at record
    # creation, so an invalid key on a row that reaches here is a corrupt or
    # legacy row. It only matters when the broker actually partitions (else
    # the key is ignored during routing); there, abandon it at once —
    # terminal, no retry — rather than retrying forever. The abandoned row
    # keeps its key, so it holds that key's later rows until an operator
    # retries or discards it; other keys keep flowing.
    #
    # Check ``is not None`` rather than truthiness: ``None`` is the
    # legitimate value for a non-partitioned category and must skip
    # validation, but an empty string is never legitimate (a fresh row
    # can't get one — ``invalid_partition_key_reason`` blocks it at
    # creation) and must still hit the check below rather than being
    # treated the same as "no key".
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
    # Guard the abandon transaction: if the row was cleaned up
    # between claim and here (``get`` raises), swallow it and report the row
    # rejected so the poisoned row does not abort the rest of the batch in
    # ``process_batch`` and throttle the poll loop. A row another worker
    # claimed since, before the read or between the read and the save, is
    # left to that worker and also reported rejected.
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
    # a failed abandon must not abort the batch; logged, row retried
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

            # Update final status based on broker publish result
            metrics = get_domain_metrics(processor.engine.domain)
            if publish_success:
                _mark_published(
                    processor, fresh, metrics, stream_category, message_type
                )
            elif _still_claimed(fresh, message):
                _mark_publish_failed(processor, fresh, metrics, span, publish_error)
            else:
                return None

            # Save the final status
            outbox_repo.add(fresh)

            # Capture the terminal status inside the UoW, while the session is
            # live, for the trace emit after commit: reading it post-commit
            # could touch an expired attribute on a closed session, and the
            # record() argument is evaluated even when the recorder is inactive.
            marked_id = str(fresh.id)
            marked_status = fresh.status

            # UnitOfWork commits here - either all operations succeed or all rollback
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
    # Record OTel metrics for failed message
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

    # Record OTel metrics for published message
    metrics.outbox_published.add(1)
    # Compute outbox latency from created_at to now
    if hasattr(message, "created_at") and message.created_at:
        created = ensure_utc_aware(message.created_at)
        latency_s = (now - created).total_seconds()
        if latency_s >= 0:
            metrics.outbox_latency.record(latency_s)

    # Emit trace event — distinguish internal from external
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
    # Try to save the error state in a separate transaction
    try:
        with UnitOfWork():
            # Reload message to get fresh state (in case transaction rolled back)
            fresh_message = outbox_repo.get(message.id)
            if fresh_message and _still_claimed(fresh_message, message):
                processor._mark_message_failed(fresh_message, exc)
                outbox_repo.add(fresh_message)
    except ExpectedVersionError:
        _log_claim_taken_over(message)
    # the row stays for the next claim; logged with traceback
    except Exception:
        logger.exception(
            "outbox.status_save_failed",
            extra={"message_id": message.message_id[:8]},
        )
