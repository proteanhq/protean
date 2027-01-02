"""Broker stream subscription with retries and a dead letter queue."""

import asyncio
import logging
import os
import secrets
import socket
import time
from typing import TYPE_CHECKING, Any, override

from protean.core.subscriber import Subscriber
from protean.infra.broker import Broker
from protean.utils import fqn
from protean.utils.telemetry import get_domain_metrics

from . import BaseSubscription

if TYPE_CHECKING:
    from protean.server.engine import Engine

logger = logging.getLogger(__name__)


class BrokerSubscription(BaseSubscription):
    """Read a broker stream for one subscriber, with retries and a dead letter queue.

    A message is acknowledged (ACK) when the handler succeeds. When the handler fails,
    the subscription counts the failure in memory per message identifier. A message gets
    ``max_retries`` attempts in total, the first included:

    1. While retries remain, the subscription waits ``retry_delay_seconds`` and
       returns the message to the broker for redelivery (NACK). It emits a
       ``message.nacked`` trace event.
    2. When retries run out, the subscription moves the message to the dead letter
       queue (DLQ) stream ``{stream_name}:dlq`` and ACKs it on the original stream.
       It emits a ``message.dlq`` trace event. When ``enable_dlq`` is False, it ACKs and
       discards the message and logs a warning.

    ``domain.toml`` sets ``max_retries`` (default 3), ``retry_delay_seconds``
    (default 1) and ``enable_dlq`` (default True) under
    ``[server.broker_subscription]``. A constructor argument overrides the setting for
    one handler.

    Args:
        engine: The engine that runs the subscription.
        broker: The broker that holds the stream.
        stream_name: The stream to subscribe to.
        handler: The subscriber that handles each message.
        messages_per_tick: The number of messages to process in one tick.
        tick_interval: The seconds between ticks.
        max_retries: The attempts in total before the DLQ, the first included.
            ``None`` uses the domain setting.
        retry_delay_seconds: The delay between retries. ``None`` uses the domain
            setting.
        enable_dlq: Whether exhausted messages go to the DLQ. ``None`` uses the domain
            setting.
    """

    def __init__(
        self,
        engine: "Engine",
        broker: Broker,
        stream_name: str,
        handler: type[Subscriber],
        messages_per_tick: int = 10,
        tick_interval: float = 1,
        max_retries: int | None = None,
        retry_delay_seconds: float | None = None,
        enable_dlq: bool | None = None,
    ) -> None:
        super().__init__(engine, messages_per_tick, tick_interval)

        self.handler = handler
        self.subscriber_name = fqn(self.handler)
        self.subscriber_class_name = handler.__name__

        hostname = socket.gethostname()
        pid = os.getpid()
        random_hex = secrets.token_hex(3)
        self.subscription_id = (
            f"{self.subscriber_class_name}-{hostname}-{pid}-{random_hex}"
        )

        self.broker: Broker = broker
        self.stream_name = stream_name
        self.dlq_stream = f"{stream_name}:dlq"

        self.broker._create_group(self.stream_name, self.subscriber_name)

        # The subscription owns retry and dead-lettering for this stream. It counts
        # handler failures and publishes exhausted messages to {stream}:dlq. The call
        # tells the broker to hold and redeliver nacks with no retry ceiling of its
        # own. The broker then dead-letters no message on this stream for this
        # group. The call does nothing on a broker without its own ceiling.
        # No production adapter has one.
        self.broker._mark_subscription_owned(self.stream_name, self.subscriber_name)

        server_config = engine.domain.config.get("server", {})
        bs_config = server_config.get("broker_subscription", {})

        self.max_retries: int = (
            max_retries
            if max_retries is not None
            else int(bs_config.get("max_retries", 3))
        )
        self.retry_delay_seconds: float = (
            retry_delay_seconds
            if retry_delay_seconds is not None
            else float(bs_config.get("retry_delay_seconds", 1))
        )
        self.enable_dlq: bool = (
            enable_dlq
            if enable_dlq is not None
            else bool(bs_config.get("enable_dlq", True))
        )

        # Message identifier to retry count, held in memory only.
        self.retry_counts: dict[str, int] = {}

    @override
    async def initialize(self) -> None:
        """Claim the group's idle pending entries into this broker's consumer.

        A worker that stopped mid-batch leaves its unhandled entries pending
        under its own consumer, which no later read returns. Claiming them lets
        this subscription read them again. ``retry_counts`` is seeded with each
        entry's earlier deliveries, so a claimed message keeps its place toward
        ``max_retries``. A failure is logged and does not stop startup.
        """
        try:
            counts = await asyncio.to_thread(
                self.broker._reclaim_idle_pending,
                self.stream_name,
                self.subscriber_name,
                # None: the consumer the broker's own read uses.
                None,
                self.engine.reclaim_idle_ms,
            )
        except Exception:  # Not critical: the entries stay pending for a later start.
            logger.warning(
                f"Failed to claim idle pending messages for "
                f"{self.subscriber_name} on '{self.stream_name}'",
                exc_info=True,
            )
            return
        if counts:
            self.retry_counts.update(counts)
            logger.info(
                f"Claimed {len(counts)} idle pending message(s) for "
                f"{self.subscriber_name} on '{self.stream_name}'"
            )

    @override
    async def get_next_batch_of_messages(self) -> list[Any]:
        """Read up to ``messages_per_tick`` messages for this consumer group.

        Each message is an ``(identifier, payload)`` tuple.
        """
        messages = self.broker.read(
            self.stream_name,
            self.subscriber_name,
            limit=self.messages_per_tick,
        )

        return messages

    @override
    async def process_batch(self, messages: list[tuple[str, dict[str, Any]]]) -> int:
        """Pass each message to the subscriber, and retry or dead-letter a failed one.

        A failing message gets ``max_retries`` attempts in total, the first included,
        before it goes to the DLQ.
        """
        logger.debug(f"Processing {len(messages)} messages...")
        successful_count = 0
        metrics = get_domain_metrics(self.engine.domain)
        attrs = {
            "subscription": self.subscriber_class_name,
            "handler": self.subscriber_class_name,
            "stream": self.stream_name,
        }

        for message in messages:
            identifier, payload = message
            msg_start = time.monotonic()
            is_successful = await self.engine.handle_broker_message(
                self.handler,
                payload,
                message_id=identifier,
                stream=self.stream_name,
                worker_id=self.subscription_id,
            )
            elapsed = time.monotonic() - msg_start

            metrics.subscription_processing_duration.record(elapsed, attrs)

            # Record handler outcome independent of broker ACK
            metrics.subscription_messages_processed.add(
                1, {**attrs, "status": "ok" if is_successful else "error"}
            )

            if is_successful:
                ack_result = self.broker.ack(
                    self.stream_name, identifier, self.subscriber_name
                )
                if ack_result:
                    successful_count += 1
                    self.retry_counts.pop(identifier, None)
                else:
                    logger.warning(f"Failed to acknowledge message {identifier}")
            else:
                await self._handle_failed_message(identifier, payload)

        return successful_count

    def _increment_retry_count(self, identifier: str) -> int:
        self.retry_counts[identifier] = self.retry_counts.get(identifier, 0) + 1
        return self.retry_counts[identifier]

    async def _handle_failed_message(
        self, identifier: str, payload: dict[str, Any]
    ) -> None:
        retry_count = self._increment_retry_count(identifier)

        if retry_count < self.max_retries:
            await self._retry_message(identifier, retry_count)
        else:
            await self._exhaust_retries(identifier, payload)

    async def _retry_message(self, identifier: str, retry_count: int) -> None:
        """Wait ``retry_delay_seconds``, then NACK the message for redelivery."""
        metrics = get_domain_metrics(self.engine.domain)
        metrics.subscription_retries.add(
            1,
            {
                "subscription": self.subscriber_class_name,
                "handler": self.subscriber_class_name,
                "stream": self.stream_name,
            },
        )

        logger.debug(
            f"[{self.subscriber_class_name}] Retrying message {identifier} "
            f"(attempt {retry_count}/{self.max_retries}) "
            f"after {self.retry_delay_seconds}s delay"
        )

        self.engine.emitter.emit(
            event="message.nacked",
            stream=self.stream_name,
            message_id=identifier,
            message_type="unknown",
            status="retry",
            handler=self.subscriber_class_name,
            metadata={
                "retry_count": retry_count,
                "max_retries": self.max_retries,
            },
            worker_id=self.subscription_id,
        )

        if self.retry_delay_seconds > 0:
            await asyncio.sleep(self.retry_delay_seconds)

        nack_result = self.broker.nack(
            self.stream_name, identifier, self.subscriber_name
        )
        if not nack_result:
            logger.warning(
                f"[{self.subscriber_class_name}] Failed to NACK message {identifier}"
            )

    async def _exhaust_retries(self, identifier: str, payload: dict[str, Any]) -> None:
        """Move a message with no retries left to the DLQ, then ACK it.

        The ACK removes the message from the original stream and clears its retry
        count. With the DLQ disabled, the method ACKs and discards the message without
        a DLQ move. When the DLQ publish fails, the method does not ACK the message.
        It NACKs the message and keeps its retry count. The broker then redelivers
        the message, and the redelivery retries the DLQ move.
        """
        logger.warning(
            f"[{self.subscriber_class_name}] Message {identifier} exhausted retries "
            f"({self.max_retries} attempts), "
            f"{'moving to DLQ' if self.enable_dlq else 'discarding'}"
        )

        if not await self._move_to_dlq(identifier, payload):
            # Back off first, as the retry path does. A DLQ that is down then gets
            # retried at the retry delay and not at poll speed.
            if self.retry_delay_seconds > 0:
                await asyncio.sleep(self.retry_delay_seconds)
            nack_result = self.broker.nack(
                self.stream_name, identifier, self.subscriber_name
            )
            if not nack_result:
                logger.warning(
                    f"[{self.subscriber_class_name}] Failed to NACK message "
                    f"{identifier} after a failed DLQ publish"
                )
            return

        self.broker.ack(self.stream_name, identifier, self.subscriber_name)
        self.retry_counts.pop(identifier, None)

    async def _move_to_dlq(self, identifier: str, payload: dict[str, Any]) -> bool:
        """Publish the message to the DLQ stream and emit a ``message.dlq`` trace event.

        Returns:
            True when the message was published. True also when the DLQ is disabled,
            because there is nothing to hold. False when the publish failed, so the
            caller can hold the message for redelivery.
        """
        if not self.enable_dlq:
            return True

        try:
            dlq_message = self._create_dlq_message(identifier, payload)
            self.broker.publish(self.dlq_stream, dlq_message)

            logger.info(
                f"[{self.subscriber_class_name}] Moved message {identifier} "
                f"to DLQ stream {self.dlq_stream}"
            )

            metrics = get_domain_metrics(self.engine.domain)
            metrics.subscription_dlq_routed.add(
                1,
                {
                    "subscription": self.subscriber_class_name,
                    "handler": self.subscriber_class_name,
                    "stream": self.stream_name,
                },
            )

            msg_metadata = payload.get("metadata") or {}
            message_type = msg_metadata.get("headers", {}).get("type", "unknown")
            domain_meta = msg_metadata.get("domain") or {}
            self.engine.emitter.emit(
                event="message.dlq",
                stream=self.stream_name,
                message_id=identifier,
                message_type=message_type,
                status="error",
                handler=self.subscriber_class_name,
                metadata={
                    "dlq_stream": self.dlq_stream,
                    "retry_count": self.retry_counts.get(identifier, self.max_retries),
                },
                worker_id=self.subscription_id,
                correlation_id=domain_meta.get("correlation_id"),
                causation_id=domain_meta.get("causation_id"),
            )
            return True
        except Exception:  # The caller holds the message when the DLQ move fails.
            logger.exception(
                f"[{self.subscriber_class_name}] Failed to move message "
                f"{identifier} to DLQ"
            )
            return False

    def _create_dlq_message(
        self, identifier: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            **payload,
            "_dlq_metadata": {
                "original_stream": self.stream_name,
                "original_id": identifier,
                "consumer_group": self.subscriber_name,
                "consumer": self.subscription_id,
                "failed_at": self.engine.domain.clock.now().isoformat(),
                "retry_count": self.retry_counts.get(identifier, self.max_retries),
            },
        }
