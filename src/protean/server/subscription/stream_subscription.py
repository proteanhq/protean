"""Subscription that reads a broker stream through a consumer group."""

import asyncio
import logging
import os
import secrets
import socket
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple, override

from protean.core.command_handler import CommandHandler
from protean.core.event_handler import EventHandler
from protean.exceptions import ConfigurationError
from protean.infra.broker import Broker
from protean.port.broker import BrokerCapabilities, BrokerMessage
from protean.utils import fqn
from protean.utils.eventing import Message
from protean.utils.telemetry import get_domain_metrics

from . import BaseSubscription
from .command_idempotency import handle_once
from .profiles import _BLOCKING_TIMEOUT_ERROR, CircuitBreakerState

if TYPE_CHECKING:
    from protean.server.engine import Engine

    from .profiles import SubscriptionConfig

logger = logging.getLogger(__name__)

# ``poll()`` sleeps in short slices while the breaker is OPEN inside its reset
# window. One long sleep would make shutdown wait.
_CIRCUIT_OPEN_SLEEP_CAP_SECONDS = 1.0


class StreamSubscription(BaseSubscription):
    """Subscription that reads one Redis Stream with blocking reads.

    The handler receives messages from the stream through the Redis Streams
    blocking read, with low latency and no CPU-heavy polling. With priority
    lanes on, the subscription reads two streams. The primary stream, such as
    ``customer``, carries production traffic and is always drained first. The
    backfill stream, such as ``customer:backfill``, carries migration and bulk
    traffic and is read only when the primary stream is empty. Production
    events are therefore always processed before backfill events.

    Each tuning option left as ``None`` falls back to the domain config
    (``server.messages_per_tick`` or ``server.stream_subscription.<option>``),
    then to the default named below.

    Args:
        engine: The engine that runs this subscription.
        stream_category: The stream to read.
        handler: The event or command handler that processes the messages.
        messages_per_tick: Messages to process per tick. Default 10.
        blocking_timeout_ms: Timeout in milliseconds for blocking reads.
            Default 5000.
        max_retries: Attempts in total before a message moves to the DLQ, the first
            included. Default 3.
        retry_delay_seconds: Delay between retries in seconds. Default 1.
        enable_dlq: Whether to use a dead letter queue. Default True.
        circuit_breaker_threshold: Consecutive handler failures that trip
            the circuit breaker OPEN. Default 10.
        circuit_breaker_reset_seconds: Seconds an OPEN breaker waits
            before allowing a single HALF_OPEN probe. Default 60.

    Raises:
        ConfigurationError: The resolved ``blocking_timeout_ms`` is not
            positive.
    """

    # True when a read helper caught a broker error in this loop turn.
    _read_failed: bool = False

    config: "SubscriptionConfig | None" = None
    """The resolved configuration, or None when built without one."""

    def __init__(
        self,
        engine: "Engine",
        stream_category: str,
        handler: type[EventHandler | CommandHandler],
        messages_per_tick: int | None = None,
        blocking_timeout_ms: int | None = None,
        max_retries: int | None = None,
        retry_delay_seconds: float | None = None,
        enable_dlq: bool | None = None,
        circuit_breaker_threshold: int | None = None,
        circuit_breaker_reset_seconds: float | None = None,
    ) -> None:
        server_config = engine.domain.config.get("server", {})
        stream_config = server_config.get("stream_subscription", {})

        resolved_messages_per_tick: int = (
            messages_per_tick
            if messages_per_tick is not None
            else int(server_config.get("messages_per_tick", 10))
        )
        resolved_blocking_timeout_ms: int = (
            blocking_timeout_ms
            if blocking_timeout_ms is not None
            else int(stream_config.get("blocking_timeout_ms", 5000))
        )
        # ``validate()`` rejects this too, but the constructor is also reached
        # without a ``SubscriptionConfig``. A zero wait would spin the poll loop.
        if resolved_blocking_timeout_ms <= 0:
            raise ConfigurationError(
                f"{_BLOCKING_TIMEOUT_ERROR}, got {resolved_blocking_timeout_ms}"
            )
        resolved_max_retries: int = (
            max_retries
            if max_retries is not None
            else int(stream_config.get("max_retries", 3))
        )
        resolved_retry_delay_seconds: float = (
            retry_delay_seconds
            if retry_delay_seconds is not None
            else float(stream_config.get("retry_delay_seconds", 1))
        )
        resolved_enable_dlq: bool = (
            enable_dlq
            if enable_dlq is not None
            else bool(stream_config.get("enable_dlq", True))
        )
        resolved_circuit_breaker_threshold: int = (
            circuit_breaker_threshold
            if circuit_breaker_threshold is not None
            else int(stream_config.get("circuit_breaker_threshold", 10))
        )
        resolved_circuit_breaker_reset_seconds: float = (
            circuit_breaker_reset_seconds
            if circuit_breaker_reset_seconds is not None
            else float(stream_config.get("circuit_breaker_reset_seconds", 60))
        )

        # The blocking read timeout paces the loop, so the tick interval is 0.
        super().__init__(engine, resolved_messages_per_tick, tick_interval=0)

        self.handler = handler
        self.subscriber_name = fqn(self.handler)
        self.subscriber_class_name = self.handler.__name__

        self.subscription_id = self._generate_subscription_id()

        self.stream_category = stream_category
        self.blocking_timeout_ms: int = resolved_blocking_timeout_ms
        self.max_retries: int = resolved_max_retries
        self.retry_delay_seconds: float = resolved_retry_delay_seconds
        self.enable_dlq: bool = resolved_enable_dlq

        # The circuit breaker pauses reads when the handler keeps failing. It
        # counts consecutive handler-outcome failures. The ``consecutive_errors``
        # backoff in ``poll()`` is separate and covers broker and read
        # exceptions. All breaker state is in memory, per instance.
        self.circuit_breaker_threshold: int = resolved_circuit_breaker_threshold
        self.circuit_breaker_reset_seconds: float = (
            resolved_circuit_breaker_reset_seconds
        )
        self.circuit_state: CircuitBreakerState = CircuitBreakerState.CLOSED
        self.consecutive_handler_failures: int = 0
        self.circuit_opened_at: float | None = None

        # Set in initialize() from the broker's STREAM_RETENTION flag. The
        # default matters because PartitionedStreamSubscription overrides
        # initialize() without calling it.
        self._trims_stream: bool = False

        self.consumer_name = self.subscription_id

        # Every consumer of the same handler shares this group.
        self.consumer_group = self.subscriber_name

        self.dlq_stream = f"{self.stream_category}:dlq"

        # Keyed by stream and entry id, through ``_retry_key``.
        self.retry_counts: dict[str, int] = {}

        self.broker: Broker | None = None

        lanes_config = server_config.get("priority_lanes", {})
        self._lanes_enabled = lanes_config.get("enabled", False)
        self._backfill_suffix = lanes_config.get("backfill_suffix", "backfill")
        self.backfill_stream = f"{self.stream_category}:{self._backfill_suffix}"
        self.backfill_dlq_stream = f"{self.backfill_stream}:dlq"

        # A method uses this stream when the caller passes none. Standard mode has
        # only this one stream.
        self._default_stream = self.stream_category

    @classmethod
    def from_config(
        cls,
        engine: "Engine",
        stream_category: str,
        handler: type[EventHandler | CommandHandler],
        config: "SubscriptionConfig",
    ) -> "StreamSubscription":
        """Create a StreamSubscription from a SubscriptionConfig.

        Raises:
            ConfigurationError: ``config.subscription_type`` is not STREAM.

        Example:
            >>> config = SubscriptionConfig.from_profile(SubscriptionProfile.PRODUCTION)
            >>> subscription = StreamSubscription.from_config(
            ...     engine, "orders", OrderEventHandler, config
            ... )
        """
        # Import here to avoid circular imports
        from .profiles import SubscriptionType  # noqa: PLC0415

        if config.subscription_type != SubscriptionType.STREAM:
            raise ConfigurationError(
                f"Cannot create StreamSubscription from config with "
                f"subscription_type={config.subscription_type.value}. "
                f"Expected subscription_type=stream."
            )

        subscription = cls(
            engine=engine,
            stream_category=stream_category,
            handler=handler,
            messages_per_tick=config.messages_per_tick,
            blocking_timeout_ms=config.blocking_timeout_ms,
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
            enable_dlq=config.enable_dlq,
            circuit_breaker_threshold=config.circuit_breaker_threshold,
            circuit_breaker_reset_seconds=config.circuit_breaker_reset_seconds,
        )
        subscription.config = config
        return subscription

    def _generate_subscription_id(self) -> str:
        hostname = socket.gethostname()
        pid = os.getpid()
        random_hex = secrets.token_hex(3)
        return f"{self.subscriber_class_name}-{hostname}-{pid}-{random_hex}"

    @override
    async def initialize(self) -> None:
        """Bind the default broker and make sure the consumer group exists.

        Then claim the group's idle pending entries into this consumer and
        remove the consumers an earlier run of this process left in the group.
        With priority lanes on, do the same for the backfill stream.

        Raises:
            RuntimeError: No default broker is configured.
        """
        self.broker = self.engine.domain.brokers.get("default")
        if not self.broker:
            raise RuntimeError(
                f"No default broker configured for StreamSubscription {self.subscriber_name}"
            )

        self._trims_stream = (
            BrokerCapabilities.STREAM_RETENTION in self.broker.capabilities
        )

        try:
            await asyncio.to_thread(
                self.broker._create_group, self.stream_category, self.consumer_group
            )
        except Exception as e:  # logs which group failed, then re-raises
            logger.error(f"Failed to ensure consumer group {self.consumer_group}: {e}")
            raise

        # The subscription owns retry and dead-lettering for this stream. It
        # counts handler failures and publishes exhausted messages to
        # ``{stream}:dlq``. The call tells the broker to hold and redeliver nacks
        # with no retry ceiling of its own, so the broker never dead-letters a
        # message first. It does nothing on a broker with no ceiling of its own,
        # which covers all production adapters.
        self.broker._mark_subscription_owned(self.stream_category, self.consumer_group)

        # Claim before the cleanup. The cleanup skips a consumer that still has
        # pending entries. After the claim, it can remove a stopped consumer of
        # this host and process in the same start.
        await self._reclaim_idle_pending(self.stream_category)

        try:
            removed = await asyncio.to_thread(
                self.broker._remove_stale_consumers,
                self.stream_category,
                self.consumer_group,
                self.subscription_id,
            )
            if removed > 0:
                logger.info(
                    f"Cleaned up {removed} stale consumer(s) for "
                    f"{self.subscriber_name} on '{self.stream_category}'"
                )
        except Exception:
            # A failed cleanup must not stop startup.
            logger.warning(
                f"Failed to clean up stale consumers for "
                f"{self.subscriber_name} on '{self.stream_category}'",
                exc_info=True,
            )

        if self._lanes_enabled:
            try:
                await asyncio.to_thread(
                    self.broker._create_group, self.backfill_stream, self.consumer_group
                )
            except Exception as e:  # logs which backfill group failed, then re-raises
                logger.error(
                    f"Failed to ensure backfill consumer group "
                    f"{self.consumer_group} on {self.backfill_stream}: {e}"
                )
                raise

            # The subscription owns retry and the DLQ for the backfill stream too.
            self.broker._mark_subscription_owned(
                self.backfill_stream, self.consumer_group
            )

            await self._reclaim_idle_pending(self.backfill_stream)

            try:
                removed = await asyncio.to_thread(
                    self.broker._remove_stale_consumers,
                    self.backfill_stream,
                    self.consumer_group,
                    self.subscription_id,
                )
                if removed > 0:
                    logger.info(
                        f"Cleaned up {removed} stale consumer(s) for "
                        f"{self.subscriber_name} on '{self.backfill_stream}'"
                    )
            except Exception:
                # A failed cleanup must not stop startup.
                logger.warning(
                    f"Failed to clean up stale consumers for "
                    f"{self.subscriber_name} on '{self.backfill_stream}'",
                    exc_info=True,
                )

            logger.debug(
                f"Initialized priority lanes for {self.subscriber_name}: "
                f"primary='{self.stream_category}', backfill='{self.backfill_stream}'"
            )

        logger.debug(
            f"Initialized subscription for {self.subscriber_name} "
            f"on stream '{self.stream_category}' with consumer group '{self.consumer_group}'"
        )

    async def _reclaim_idle_pending(self, stream: str) -> None:
        """Claim the group's idle pending entries on ``stream`` into this consumer.

        Sets ``retry_counts`` to each entry's earlier deliveries, keyed by
        ``stream`` and entry id. A claimed message thus keeps its earlier attempts
        toward ``max_retries``. A failure is logged and does not stop startup.
        """
        assert self.broker is not None, "Broker not initialized"
        try:
            counts = await asyncio.to_thread(
                self.broker._reclaim_idle_pending,
                stream,
                self.consumer_group,
                self.consumer_name,
                self.engine.reclaim_idle_ms,
            )
        except Exception:  # non-critical: the entries stay pending for a later start
            logger.warning(
                f"Failed to claim idle pending messages for "
                f"{self.subscriber_name} on '{stream}'",
                exc_info=True,
            )
            return
        if counts:
            self.retry_counts.update(
                {self._retry_key(stream, i): c for i, c in counts.items()}
            )
            logger.info(
                f"Claimed {len(counts)} idle pending message(s) for "
                f"{self.subscriber_name} on '{stream}'"
            )

    @override
    async def poll(self) -> None:
        """Read and process messages until the subscription stops or drains.

        With priority lanes enabled, the backfill stream is read only when the
        primary stream is empty, and within one read the primary messages are
        processed before the backfill messages.
        """
        batches = _BatchCount()
        consecutive_errors = 0

        while self.keep_going and not self._quiescing():
            try:
                # An OPEN breaker pauses reads in lanes mode and standard mode,
                # so pending messages stay in the stream's pending entries list
                # for redelivery. This check never acks an unprocessed message.
                if not await self._circuit_permits_reads():
                    continue

                # The read is inside the block too: a read that returns
                # messages has delivered them, so they count as in flight.
                with self._batch_in_flight():
                    started = time.monotonic()
                    self._read_failed = False
                    if self._lanes_enabled:
                        turn = await _run_lanes_turn(self, batches)
                    else:
                        turn = await _run_standard_turn(self, batches)
                    if turn.stop:
                        break
                    self._record_tick(started, turn.had_work)
                    if turn.yield_after:
                        await asyncio.sleep(0)

                consecutive_errors = 0

            except asyncio.CancelledError:
                logger.info(f"Subscription cancelled: {self.subscriber_name}")
                break
            except Exception:  # keep the subscription alive; logged, then back off
                self._forget_idle_tick()
                consecutive_errors += 1
                logger.exception(
                    f"Error in subscription {self.subscriber_name} "
                    f"(attempt {consecutive_errors})"
                )
                backoff = min(2 ** (consecutive_errors - 1), 30)
                await asyncio.sleep(backoff)

    def _tick_outcome(self, messages: list[Any]) -> bool | None:
        """Return whether a poll-loop turn found work, or ``None`` when a read failed.

        The read helpers log a broker error and return no messages. After a
        failed read, the loop cannot tell from an empty result whether work is
        pending.
        """
        if messages:
            return True
        return None if self._read_failed else False

    async def _circuit_permits_reads(self) -> bool:
        """Return whether the circuit breaker allows a read in this loop turn.

        Lanes mode and standard mode share this check. A CLOSED or HALF_OPEN
        breaker allows the read. An OPEN breaker inside its reset window pauses
        reads. It sleeps for the rest of the window, up to
        ``_CIRCUIT_OPEN_SLEEP_CAP_SECONDS``, and returns ``False``. The caller
        then skips this turn. No message is read or acked, so pending messages
        stay for redelivery. An
        OPEN breaker past its reset window moves to HALF_OPEN and allows a single
        probe read.
        """
        if self.circuit_state != CircuitBreakerState.OPEN:
            return True

        opened_at = self.circuit_opened_at
        if opened_at is not None:
            remaining = self.circuit_breaker_reset_seconds - (
                time.monotonic() - opened_at
            )
            if remaining > 0:
                await asyncio.sleep(min(remaining, _CIRCUIT_OPEN_SLEEP_CAP_SECONDS))
                return False

        self._transition_to_half_open()
        return True

    def _current_batch_size(self) -> int:
        """Return the number of messages to read in this turn.

        A HALF_OPEN breaker probes with a single message, so one outcome decides
        whether it closes or opens again.
        """
        if self.circuit_state == CircuitBreakerState.HALF_OPEN:
            return 1
        return self.messages_per_tick

    def _record_handler_outcome(self, is_successful: bool) -> None:
        """Advance the circuit breaker on a single handler outcome.

        ``process_batch`` calls this once per message, after the handler result
        is known. The breaker counts a handler failure once, even when the
        message then goes to the DLQ. ``process_batch`` acks or nacks a message
        that fails to deserialize before the handler runs, so the failure never
        reaches this method and does not advance the breaker.

        Args:
            is_successful: The handler outcome for the message, independent of
                the broker ack result.
        """
        if is_successful:
            self.consecutive_handler_failures = 0
            if self.circuit_state == CircuitBreakerState.HALF_OPEN:
                self._close_circuit()
            return

        self.consecutive_handler_failures += 1
        if self.circuit_state == CircuitBreakerState.HALF_OPEN:
            # A failing probe re-opens the breaker and restarts the timer.
            self._open_circuit()
        elif (
            self.circuit_state == CircuitBreakerState.CLOSED
            and self.consecutive_handler_failures >= self.circuit_breaker_threshold
        ):
            self._open_circuit()

    def _open_circuit(self) -> None:
        """Move the breaker to OPEN and (re)start the reset timer."""
        self.circuit_state = CircuitBreakerState.OPEN
        self.circuit_opened_at = time.monotonic()
        self._emit_circuit_transition("opened")

    def _close_circuit(self) -> None:
        """Move the breaker to CLOSED and clear failure state."""
        self.circuit_state = CircuitBreakerState.CLOSED
        self.circuit_opened_at = None
        self.consecutive_handler_failures = 0
        self._emit_circuit_transition("closed")

    def _transition_to_half_open(self) -> None:
        """Move the breaker to HALF_OPEN to allow a single probe read."""
        self.circuit_state = CircuitBreakerState.HALF_OPEN
        self._emit_circuit_transition("half_open")

    def _emit_circuit_transition(self, state: str) -> None:
        """Record the metric and emit the trace for a breaker transition.

        Both are best effort and run after the state has changed. An
        instrumentation failure therefore never changes the state machine's
        outcome. The
        trace emitter catches its own errors. This method catches a metric
        failure, so a failing exporter cannot unwind ``process_batch`` and force
        a needless redelivery.

        Args:
            state: ``"opened"``, ``"closed"`` or ``"half_open"``.
        """
        try:
            metrics = get_domain_metrics(self.engine.domain)
            metrics.subscription_circuit_breaker_state.add(
                1,
                {
                    "subscription": self.subscriber_class_name,
                    "handler": self.subscriber_class_name,
                    "state": state,
                },
            )
        except Exception as e:  # noqa: BLE001 - telemetry must not break processing
            logger.warning(f"Failed to record circuit breaker metric: {e}")

        self.engine.emitter.emit(
            event=f"subscription.circuit_breaker.{state}",
            stream=self.stream_category,
            message_id=self.subscription_id,
            message_type="circuit_breaker",
            status=state,
            handler=self.subscriber_class_name,
            metadata={
                "consecutive_handler_failures": self.consecutive_handler_failures,
                "circuit_breaker_threshold": self.circuit_breaker_threshold,
            },
            worker_id=self.subscription_id,
        )

    async def _maybe_trim(self, stream: str) -> None:
        """Trim ``stream`` to what every consumer group has acknowledged.

        Called after each processed batch, on the exact stream the batch came
        from, primary or backfill. Returns at once when the broker does not
        declare ``STREAM_RETENTION``. The method logs an exception from the trim,
        such as a lost connection, and does not raise it. A trim failure
        therefore never stalls processing.
        """
        if not self._trims_stream or not self.broker:
            return

        try:
            await asyncio.to_thread(self.broker._trim, stream)
        except Exception as e:  # noqa: BLE001 - best effort: a failed trim retries next time
            logger.warning(f"Error trimming stream {stream}: {e}")

    async def _read_primary_nonblocking(self) -> list[BrokerMessage]:
        """Read the primary (production) stream without blocking.

        With ``timeout_ms=0`` the call returns at once when no message is
        available. The read therefore never blocks on the primary stream while
        backfill work may be waiting.

        Returns:
            ``(id, payload)`` tuples from the primary stream.
        """
        if not self.broker:
            return []

        try:
            return await asyncio.to_thread(
                self.broker.read_blocking,
                stream=self.stream_category,
                consumer_group=self.consumer_group,
                consumer_name=self.consumer_name,
                timeout_ms=0,
                limit=self._current_batch_size(),
            )
        except Exception as e:  # noqa: BLE001 - read loop: log briefly and retry
            logger.error(f"Error reading primary stream {self.stream_category}: {e}")
            self._read_failed = True
            return []

    async def _read_lanes_blocking(
        self,
    ) -> tuple[list[BrokerMessage], list[BrokerMessage]]:
        """Read the primary and backfill streams in one blocking call.

        Uses ``read_blocking_streams`` with a timeout capped at 1 second, so the
        poll loop re-checks for shutdown at least once a second. On the Redis
        broker, a message on either stream ends the wait. The subscription
        therefore picks up at once a production message that arrives while it is
        idle.

        Returns:
            A ``(primary, backfill)`` pair of ``(id, payload)`` tuple lists.
        """
        if not self.broker:
            return [], []

        try:
            result = await asyncio.to_thread(
                self.broker.read_blocking_streams,
                streams=[self.stream_category, self.backfill_stream],
                consumer_group=self.consumer_group,
                consumer_name=self.consumer_name,
                timeout_ms=min(self.blocking_timeout_ms, 1000),
                limit=self._current_batch_size(),
            )
        except Exception as e:  # noqa: BLE001 - read loop: log briefly and retry
            logger.error(
                f"Error reading streams {self.stream_category} and "
                f"{self.backfill_stream}: {e}"
            )
            self._read_failed = True
            return [], []

        return (
            result.get(self.stream_category) or [],
            result.get(self.backfill_stream) or [],
        )

    @override
    async def get_next_batch_of_messages(self) -> list[BrokerMessage]:
        """Read the next batch with one blocking read.

        On Redis Streams the read is ``XREADGROUP`` with ``BLOCK``, which waits
        for new messages without polling.

        Returns:
            The next batch as ``(id, payload)`` tuples.
        """
        if not self.broker:
            logger.error("Broker not initialized")
            return []

        try:
            # The thread keeps the blocking call off the event loop, so other
            # tasks keep running.
            messages = await asyncio.to_thread(
                self.broker.read_blocking,
                stream=self.stream_category,
                consumer_group=self.consumer_group,
                consumer_name=self.consumer_name,
                timeout_ms=self.blocking_timeout_ms,
                limit=self._current_batch_size(),
            )

            return messages
        except Exception as e:  # noqa: BLE001 - read loop: log briefly and retry
            logger.error(f"Error reading messages from stream: {e}")
            self._read_failed = True
            return []

    @override
    async def process_batch(
        self,
        messages: Sequence[tuple[str, dict[str, Any]]],
        stream: str | None = None,
    ) -> int:
        """Process a batch, with retries and the dead letter queue for failed messages.

        Each message goes to the engine's ``handle_message``.

        Args:
            messages: The batch as ``(id, payload)`` tuples.
            stream: The source stream of the messages. The ack, nack and DLQ
                calls target it. Defaults to the primary stream.

        Returns:
            The number of messages processed successfully.
        """
        stream = stream or self._default_stream

        logger.debug(
            f"[{self.subscriber_class_name}] Received {len(messages)} message(s)"
        )
        successful_count = 0
        metrics = get_domain_metrics(self.engine.domain)
        attrs = {
            "subscription": self.subscriber_class_name,
            "handler": self.subscriber_class_name,
            "stream": stream,
        }

        for identifier, payload in messages:
            message = await self._deserialize_message(identifier, payload, stream)
            if not message:
                continue  # Deserialization failed, and the entry is already acked or nacked

            assert message.metadata is not None, "Message metadata cannot be None"
            message_type = message.metadata.headers.type or "unknown"
            short_id = (message.metadata.headers.id or identifier)[:8]

            logger.info(
                f"[{self.subscriber_class_name}] Processing {message_type} "
                f"(ID: {short_id}...)"
            )

            msg_start = time.monotonic()
            is_successful = await handle_once(
                self.engine, self.handler, message, worker_id=self.subscription_id
            )
            elapsed = time.monotonic() - msg_start

            metrics.subscription_processing_duration.record(elapsed, attrs)

            # The metric records the handler outcome, independent of the broker ack.
            metrics.subscription_messages_processed.add(
                1, {**attrs, "status": "ok" if is_successful else "error"}
            )

            # The breaker advances on the handler outcome alone. The ack, nack and
            # DLQ steps below run whatever the breaker state is.
            self._record_handler_outcome(is_successful)

            if is_successful:
                if await self._acknowledge_message(identifier, message, stream):
                    successful_count += 1
                    logger.info(
                        f"[{self.subscriber_class_name}] Completed {message_type} "
                        f"(ID: {short_id}...): acked"
                    )
            else:
                logger.warning(
                    f"[{self.subscriber_class_name}] Failed {message_type} "
                    f"(ID: {short_id}...): retrying"
                )
                await self.handle_failed_message(identifier, payload, stream)

        return successful_count

    async def _deserialize_message(
        self, identifier: str, payload: dict[str, Any], stream: str | None = None
    ) -> Message | None:
        """Deserialize a broker entry, or ack or nack the entry when it cannot be.

        Returns:
            The message, or ``None`` when deserialization fails. On a failure
            with the DLQ on, the entry is published to the DLQ and then acked.
            With the DLQ off, the entry is acked and dropped. When the DLQ
            publish fails, the entry is nacked after ``retry_delay_seconds`` and
            stays pending for redelivery. A failed ack is logged, and the entry
            then stays pending.
        """
        stream = stream or self._default_stream
        try:
            return Message.deserialize(payload)
        except Exception as e:  # noqa: BLE001 - logged, then sent to the DLQ if enabled
            logger.error(f"Deserialization failed for message {identifier}: {e}")
            moved = await self.move_to_dlq(identifier, payload, stream)
            await self._settle_after_dlq(identifier, moved, stream)
            return None

    async def _acknowledge_message(
        self,
        identifier: str,
        message: Message | None = None,
        stream: str | None = None,
    ) -> bool:
        """Ack a processed message, and return whether the broker acked it.

        Args:
            identifier: The broker entry id to ack.
            message: The deserialized message, for the trace metadata.
            stream: The stream to ack on. Defaults to the primary stream.
        """
        assert self.broker is not None, "Broker not initialized"
        stream = stream or self._default_stream
        ack_result = self.broker.ack(stream, identifier, self.consumer_group)
        if ack_result:
            self.retry_counts.pop(self._retry_key(stream, identifier), None)

            if message and message.metadata:
                self.engine.emitter.emit(
                    event="message.acked",
                    stream=stream,
                    message_id=message.metadata.headers.id or identifier,
                    message_type=message.metadata.headers.type or "unknown",
                    handler=self.subscriber_class_name,
                    worker_id=self.subscription_id,
                    correlation_id=(
                        message.metadata.domain.correlation_id
                        if message.metadata.domain
                        else None
                    ),
                    causation_id=(
                        message.metadata.domain.causation_id
                        if message.metadata.domain
                        else None
                    ),
                )

            return True
        else:
            logger.warning(f"Failed to acknowledge message {identifier}")
            return False

    async def handle_failed_message(
        self, identifier: str, payload: dict[str, Any], stream: str | None = None
    ) -> None:
        """Retry a failed message, or move it to the DLQ after ``max_retries``.

        Args:
            identifier: The broker entry id.
            payload: The raw message payload.
            stream: The stream the message came from. Defaults to the primary
                stream.
        """
        stream = stream or self._default_stream
        retry_count = self._increment_retry_count(identifier, stream)

        if retry_count < self.max_retries:
            await self._retry_message(identifier, retry_count, stream)
        else:
            await self._exhaust_retries(identifier, payload, stream)

    @staticmethod
    def _retry_key(stream: str, identifier: str) -> str:
        """Return the ``retry_counts`` key for entry *identifier* on *stream*."""
        # The primary and backfill streams assign ids independently, so the
        # same id can be pending on both and must not share a counter.
        return f"{stream}:{identifier}"

    def _increment_retry_count(self, identifier: str, stream: str) -> int:
        """Increment and return the retry count for a message on *stream*."""
        key = self._retry_key(stream, identifier)
        self.retry_counts[key] = self.retry_counts.get(key, 0) + 1
        return self.retry_counts[key]

    async def _retry_message(
        self, identifier: str, retry_count: int, stream: str | None = None
    ) -> None:
        """Nack a failed message after ``retry_delay_seconds`` for redelivery.

        Args:
            identifier: The broker entry id to nack.
            retry_count: Current retry attempt number.
            stream: The stream to nack on. Defaults to the primary stream.
        """
        assert self.broker is not None, "Broker not initialized"
        stream = stream or self._default_stream

        metrics = get_domain_metrics(self.engine.domain)
        metrics.subscription_retries.add(
            1,
            {
                "subscription": self.subscriber_class_name,
                "handler": self.subscriber_class_name,
                "stream": stream,
            },
        )

        logger.debug(
            f"Retrying message {identifier} (attempt {retry_count}/{self.max_retries}) "
            f"after {self.retry_delay_seconds}s delay"
        )

        self.engine.emitter.emit(
            event="message.nacked",
            stream=stream,
            message_id=identifier,
            message_type="unknown",
            status="retry",
            handler=self.subscriber_class_name,
            metadata={"retry_count": retry_count, "max_retries": self.max_retries},
            worker_id=self.subscription_id,
        )

        await asyncio.sleep(self.retry_delay_seconds)

        self.broker.nack(stream, identifier, self.consumer_group)

    async def _exhaust_retries(
        self, identifier: str, payload: dict[str, Any], stream: str | None = None
    ) -> None:
        """Move a message that has used all its retries to the DLQ, then ack it.

        The DLQ move happens only when the DLQ is on. The retry count is cleared
        after the ack call, also when the ack fails. When the DLQ publish fails, the message is not acked and keeps its
        retry count. It is nacked instead, so the broker redelivers it and the
        DLQ move runs again. The message is never lost unnoticed.

        Args:
            identifier: The broker entry id.
            payload: The raw message payload.
            stream: The stream to ack on. Defaults to the primary stream.
        """
        assert self.broker is not None, "Broker not initialized"
        stream = stream or self._default_stream
        logger.warning(
            f"Message {identifier} exhausted retries ({self.max_retries} attempts), "
            f"{'moving to DLQ' if self.enable_dlq else 'discarding'}"
        )
        moved = await self.move_to_dlq(identifier, payload, stream)
        # On a failed DLQ publish the retry count stays, so the redelivery takes
        # the exhaust path and tries the DLQ move again.
        await self._settle_after_dlq(identifier, moved, stream)

    async def _settle_after_dlq(
        self, identifier: str, moved: bool, stream: str
    ) -> None:
        """Ack the entry when ``moved`` is true, else back off and nack it.

        ``moved`` is the result of ``move_to_dlq``. After the ack call, the
        entry's retry count is cleared, also when the ack fails and the entry
        stays pending. A nack keeps the retry count.
        """
        assert self.broker is not None, "Broker not initialized"
        if not moved:
            # The DLQ publish failed, so the message is held for redelivery and
            # not acked. As on the retry path, the method sleeps first. The stream
            # poll loop reads pending messages again with no delay between polls,
            # so without the sleep a DLQ that is down would see a publish attempt
            # on every poll.
            await asyncio.sleep(self.retry_delay_seconds)
            nack_result = self.broker.nack(stream, identifier, self.consumer_group)
            if not nack_result:
                logger.warning(
                    f"Failed to NACK message {identifier} after a failed DLQ publish"
                )
            return

        # The DLQ move succeeded, or the DLQ is off. The ack removes the message
        # from the pending list.
        if not self.broker.ack(stream, identifier, self.consumer_group):
            logger.warning(f"Failed to ACK message {identifier} after the DLQ step")
        self.retry_counts.pop(self._retry_key(stream, identifier), None)

    async def move_to_dlq(
        self, identifier: str, payload: dict[str, Any], stream: str | None = None
    ) -> bool:
        """Publish a failed message to the dead letter queue of its source stream.

        A primary message goes to ``stream:dlq``, and a backfill message goes to
        ``stream:backfill:dlq``.

        Args:
            identifier: The original broker entry id.
            payload: The raw message payload.
            stream: The source stream. Defaults to the primary stream.

        Returns:
            ``True`` when the message reached the DLQ, or when the DLQ is off and
            there is nothing to hold. ``False`` when the publish failed, so the
            caller can hold the message for redelivery and not ack it.
        """
        if not self.enable_dlq:
            return True

        assert self.broker is not None, "Broker not initialized"
        stream = stream or self._default_stream

        if stream == self.backfill_stream:
            dlq_target = self.backfill_dlq_stream
        else:
            dlq_target = self.dlq_stream

        try:
            dlq_message = self._create_dlq_message(identifier, payload, stream)
            self.broker.publish(dlq_target, dlq_message)
        except Exception:  # a failed DLQ move returns False to the caller; logged
            logger.exception(f"Failed to move message {identifier} to DLQ")
            return False

        logger.info(f"Moved message {identifier} to DLQ stream {dlq_target}")
        # The message is on the DLQ from here on. A metric or trace failure, such
        # as one from a malformed ``metadata`` value, must not report the move as
        # failed: the caller would nack and publish a second DLQ copy.
        try:
            self._record_dlq_move(identifier, payload, stream, dlq_target)
        except Exception:  # observability only; the move succeeded and stays True
            logger.exception(f"Failed to record the DLQ move of message {identifier}")
        return True

    def _record_dlq_move(
        self, identifier: str, payload: dict[str, Any], stream: str, dlq_target: str
    ) -> None:
        """Count the DLQ move in the domain metrics and emit ``message.dlq``."""
        metrics = get_domain_metrics(self.engine.domain)
        metrics.subscription_dlq_routed.add(
            1,
            {
                "subscription": self.subscriber_class_name,
                "handler": self.subscriber_class_name,
                "stream": stream,
            },
        )

        msg_metadata = payload.get("metadata") or {}
        message_type = msg_metadata.get("headers", {}).get("type", "unknown")
        domain_meta = msg_metadata.get("domain") or {}
        self.engine.emitter.emit(
            event="message.dlq",
            stream=stream,
            message_id=identifier,
            message_type=message_type,
            status="error",
            handler=self.subscriber_class_name,
            metadata={
                "dlq_stream": dlq_target,
                "retry_count": self.retry_counts.get(
                    self._retry_key(stream, identifier), self.max_retries
                ),
            },
            worker_id=self.subscription_id,
            correlation_id=domain_meta.get("correlation_id"),
            causation_id=domain_meta.get("causation_id"),
        )

    def _create_dlq_message(
        self, identifier: str, payload: dict[str, Any], stream: str | None = None
    ) -> dict[str, Any]:
        """Create a DLQ message with failure metadata."""
        stream = stream or self._default_stream
        return {
            **payload,
            "_dlq_metadata": {
                "original_stream": stream,
                "original_id": identifier,
                "consumer_group": self.consumer_group,
                "consumer": self.consumer_name,
                "failed_at": self.engine.domain.clock.now().isoformat(),
                "retry_count": self.retry_counts.get(
                    self._retry_key(stream, identifier), self.max_retries
                ),
            },
        }

    @override
    async def cleanup(self) -> None:
        """Log the end of the subscription during shutdown.

        ``retry_counts`` is kept: shutdown calls this before the in-flight
        batch has finished, and a message that fails in the drain window must
        still count its earlier attempts toward ``max_retries``.
        """
        logger.debug(f"Cleanup completed for subscription: {self.subscriber_name}")


@dataclass
class _BatchCount:
    """Count of the batches ``StreamSubscription.poll`` has processed.

    ``poll`` owns the count, and ``_run_lanes_turn`` and ``_run_standard_turn``
    add to it after each batch. When a later step of the same turn raises, a
    batch counted before it stays counted.
    """

    value: int = 0


class _PollTurn(NamedTuple):
    """What one turn of ``StreamSubscription.poll`` did, for the loop to act on."""

    had_work: bool | None = None
    """The ``had_work`` value for ``_record_tick``."""

    yield_after: bool = False
    """Whether the loop yields to the event loop after it records the tick."""

    stop: bool = False
    """Whether the loop stops, because a drain began before the blocking read."""


async def _run_lanes_turn(
    subscription: StreamSubscription, batches: _BatchCount
) -> _PollTurn:
    """Read and process one priority-lanes turn of ``StreamSubscription.poll``."""
    messages = await subscription._read_primary_nonblocking()

    if messages:
        await subscription.process_batch(messages, stream=subscription.stream_category)
        await subscription._maybe_trim(subscription.stream_category)
        batches.value += 1
        # The loop checks the primary stream again at once, and yields every
        # tenth batch.
        return _PollTurn(had_work=True, yield_after=batches.value % 10 == 0)

    # The primary stream is empty, so one blocking read covers both streams.
    # The primary read above awaits, so a drain or shutdown can begin while this
    # turn is suspended. The check runs again before the combined read. The
    # primary read came back empty, so no message is in flight here. Stopping
    # now drops no message and pulls in no new one.
    if subscription._quiescing():
        return _PollTurn(stop=True)
    primary, backfill = await subscription._read_lanes_blocking()

    if primary:
        await subscription.process_batch(primary, stream=subscription.stream_category)
        await subscription._maybe_trim(subscription.stream_category)
        batches.value += 1

    # The backfill entries are already delivered to this consumer. They are
    # processed like the rest of one batch, even when a drain began or the
    # primary batch opened the breaker. The consumer name changes on every
    # restart. An entry left pending here therefore waits until a later start
    # claims it after ``reclaim_idle_seconds``.
    if backfill:
        await subscription.process_batch(backfill, stream=subscription.backfill_stream)
        await subscription._maybe_trim(subscription.backfill_stream)
        batches.value += 1

    return _PollTurn(
        had_work=subscription._tick_outcome(primary + backfill),
        yield_after=True,
    )


async def _run_standard_turn(
    subscription: StreamSubscription, batches: _BatchCount
) -> _PollTurn:
    """Read and process one standard-mode turn of ``StreamSubscription.poll``."""
    messages = await subscription.get_next_batch_of_messages()

    if not messages:
        # An empty result means that the blocking read timed out, which is normal.
        return _PollTurn(
            had_work=subscription._tick_outcome(messages),
            yield_after=True,
        )

    await subscription.process_batch(messages, stream=subscription.stream_category)
    await subscription._maybe_trim(subscription.stream_category)
    batches.value += 1
    # The loop yields only on every tenth batch, to keep throughput high. Each
    # yield keeps the loop responsive.
    return _PollTurn(had_work=True, yield_after=batches.value % 10 == 0)
