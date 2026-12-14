"""The inline broker, which keeps messages in process memory."""

import contextlib
import functools
import logging
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, Concatenate, override

from protean.infra.registry import brokers
from protean.port.broker import (
    DLQ_SUFFIX,
    BrokerCapabilities,
    BrokerHealth,
    BrokerMessage,
    BrokerPort,
    ConsumerGroupInfo,
    DeadLetterQueuePort,
    DLQEntry,
    dlq_metadata,
    failure_time,
    newest_failure_first,
    parse_dlq_entry,
    require_aware_cutoff,
)

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

CONSUMER_GROUP_SEPARATOR = ":"
MAX_RETRIES = 3
RETRY_DELAY = 1.0
BACKOFF_MULTIPLIER = 2.0
# A subscription-owned stream has no nack limit, so its broker-side retry
# count can grow without bound. ``backoff_multiplier`` is configurable as well.
# Either can make ``backoff_multiplier ** retry_count`` overflow the float
# (2.0 ** 1024 raises OverflowError), and the message is then never
# redelivered.
MAX_BACKOFF_DELAY = 3600.0
MESSAGE_TIMEOUT = 300.0
ENABLE_DLQ = True
OPERATION_STATE_TTL_MAX = 60.0


def _locked[**P, R](
    method: Callable[Concatenate["InlineBroker", P], R],
) -> Callable[Concatenate["InlineBroker", P], R]:
    """Run ``method`` while holding the broker's lock."""

    @functools.wraps(method)
    def wrapper(self: "InlineBroker", /, *args: P.args, **kwargs: P.kwargs) -> R:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


def _log_safely(
    log: Callable[..., None], failure_event: str, identifier: str, msg: str, *args: Any
) -> None:
    """Call ``log(msg, *args)`` and never raise an ``Exception``.

    An ``Exception`` from the log call is reported as ``failure_event`` at ERROR
    level.
    """
    try:
        log(msg, *args)
    except Exception:
        # A handler or filter that fails on one record can fail on this one too.
        with contextlib.suppress(Exception):
            logger.exception(failure_event, extra={"identifier": identifier})


class OperationState(Enum):
    """The recorded outcome of an ack or nack, which makes a repeat call idempotent."""

    PENDING = "pending"
    ACKNOWLEDGED = "acknowledged"
    NACKED = "nacked"
    FAILED = "failed"


class InlineBroker(DeadLetterQueuePort):
    """A broker that keeps every message in the memory of the running process.

    Args:
        name: The key of this broker under ``brokers`` in the domain configuration.
        domain: The domain whose configuration and clock the broker uses.
        config: The broker settings. The broker copies the mapping and reads
            ``max_retries``, ``retry_delay``, ``backoff_multiplier``,
            ``message_timeout`` and ``enable_dlq``.
    """

    broker_type = "inline"

    def __init__(self, name: str, domain: "Domain", config: Mapping[str, Any]) -> None:
        self.name = name
        self.domain = domain
        # A copy: the broker never writes to the configuration it was given.
        self.config: Mapping[str, Any] = dict(config)

        # Delivery always runs in the publishing process.
        self.is_async = False

        self._max_retries = int(self.config.get("max_retries", MAX_RETRIES))
        self._retry_delay = float(self.config.get("retry_delay", RETRY_DELAY))
        self._backoff_multiplier = float(
            self.config.get("backoff_multiplier", BACKOFF_MULTIPLIER)
        )
        self._message_timeout = float(
            self.config.get("message_timeout", MESSAGE_TIMEOUT)
        )
        self._enable_dlq = bool(self.config.get("enable_dlq", ENABLE_DLQ))
        self._operation_state_ttl = max(
            int(self._message_timeout * 3), OPERATION_STATE_TTL_MAX
        )

        # Maps each stream to its messages in arrival order, as
        # (identifier, message) pairs.
        self._messages: defaultdict[str, list[tuple[str, dict[str, Any]]]] = (
            defaultdict(list)
        )

        # Maps "stream:consumer_group" to the group's stream, name, consumers
        # and creation time.
        self._consumer_groups: dict[str, dict[str, Any]] = {}

        # Maps "stream:consumer_group" to its in-flight messages by identifier.
        # Each entry is (identifier, message, delivery timestamp).
        self._in_flight: defaultdict[
            str, dict[str, tuple[str, dict[str, Any], float]]
        ] = defaultdict(dict)

        # Maps "stream:consumer_group" to its nacked messages that wait for a
        # retry. Each entry is (identifier, message, retry count, next retry time).
        self._failed_messages: defaultdict[
            str, list[tuple[str, dict[str, Any], int, float]]
        ] = defaultdict(list)

        # Maps "stream:consumer_group" to its nacked messages due for
        # redelivery. A copy on the stream would reach the other groups and
        # add to the DLQ counts.
        self._redeliveries: defaultdict[str, list[tuple[str, dict[str, Any]]]] = (
            defaultdict(list)
        )

        # Maps "stream:consumer_group" to the retry count of each message.
        self._retry_counts: defaultdict[str, dict[str, int]] = defaultdict(dict)

        # Maps "stream:consumer_group" to its read position, so several groups
        # read one stream independently.
        self._consumer_positions: defaultdict[str, int] = defaultdict(int)

        # Maps each message identifier to the consumer groups it was delivered to.
        self._message_ownership: defaultdict[str, dict[str, bool]] = defaultdict(dict)

        # Maps each consumer group to an (operation state, timestamp) pair per
        # message identifier. A repeat ack or nack reads it and changes nothing.
        self._operation_states: defaultdict[
            str, dict[str, tuple[OperationState, float]]
        ] = defaultdict(dict)

        # Holds the "stream:consumer_group" keys a Protean subscription owns.
        # For these groups, nack holds and redelivers a message with no limit of
        # its own. The subscription dead-letters the message to {stream}:dlq.
        self._subscription_owned_groups: set[str] = set()

        # Every public method that reads or changes the state above holds this
        # lock, so a DLQ trim in a worker thread cannot interleave with a
        # replay or a publish. Reentrant: ``read`` calls ``create_group``, and
        # ``nack``, ``dlq_replay`` and ``dlq_replay_all`` call ``publish``.
        self._lock = threading.RLock()

    @property
    @override
    def capabilities(self) -> BrokerCapabilities:
        return (
            BrokerCapabilities.RELIABLE_MESSAGING | BrokerCapabilities.DEAD_LETTER_QUEUE
        )

    @override
    @_locked
    def publish(self, stream: str, message: dict[str, Any]) -> str:
        """Append ``message`` to ``stream`` and return its new UUID4 identifier."""
        identifier = str(uuid.uuid4())

        self._messages[stream].append((identifier, message))

        return identifier

    @override
    @_locked
    def read(
        self,
        stream: str,
        consumer_group: str,
        limit: int,
        *,
        new_messages: bool = False,
    ) -> list[BrokerMessage]:
        """Read up to ``limit`` messages the group has not received yet.

        The inline broker hands a message to a group once and redelivers a
        nacked one to that group alone, so ``new_messages`` makes no
        difference here.
        """
        self.create_group(stream, consumer_group)

        messages = []
        for _ in range(limit):
            message = self._next_message(stream, consumer_group)
            if message:
                messages.append(message)
            else:
                break

        return messages

    def _next_message(self, stream: str, consumer_group: str) -> BrokerMessage | None:
        """Deliver the next message in ``stream`` to ``consumer_group``, if any."""
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"

        self._cleanup_stale_messages(consumer_group, self._message_timeout)

        self._requeue_failed_messages(stream, consumer_group)

        redeliveries = self._redeliveries[group_key]
        if redeliveries:
            identifier, message = redeliveries.pop(0)
            return self._deliver(stream, consumer_group, identifier, message)

        position = self._consumer_positions[group_key]

        if position < len(self._messages[stream]):
            identifier, message = self._messages[stream][position]

            self._consumer_positions[group_key] += 1

            return self._deliver(stream, consumer_group, identifier, message)

        return None

    def _deliver(
        self,
        stream: str,
        consumer_group: str,
        identifier: str,
        message: dict[str, Any],
    ) -> BrokerMessage:
        """Hand ``identifier`` to ``consumer_group`` and hold it in flight."""
        self._message_ownership[identifier][consumer_group] = True

        # A redelivered message starts with no recorded ack or nack, so the
        # group can settle it again.
        self._clear_operation_state(consumer_group, identifier)

        self._store_in_flight_message(stream, consumer_group, identifier, message)

        return BrokerMessage(identifier, message)

    @override
    @_locked
    def ack(self, stream: str, message_id: str, consumer_group: str) -> bool:
        """Acknowledge a message, or a nacked one still in the failed-message queue.

        Returns ``False`` when the group already acknowledged the message, when
        the message was not delivered to the group, and when a state update
        raises. A log call that raises does not change the result.
        """
        try:
            self._cleanup_expired_operation_states()

            current_state = self._get_operation_state(consumer_group, message_id)
            if current_state == OperationState.ACKNOWLEDGED:
                _log_safely(
                    logger.debug,
                    "broker.inline.ack_log_failed",
                    message_id,
                    "Message '%s' already acknowledged by consumer group '%s' (idempotent)",
                    message_id,
                    consumer_group,
                )
                return False
            elif current_state == OperationState.NACKED:
                # Redis Streams lets a consumer acknowledge a nacked message,
                # which stays pending, and this broker matches it.
                _log_safely(
                    logger.debug,
                    "broker.inline.ack_log_failed",
                    message_id,
                    "Message '%s' was previously nacked, now acknowledging (similar to Redis Streams behavior)",
                    message_id,
                )

            if not self._validate_consumer_group(consumer_group):
                _log_safely(
                    logger.warning,
                    "broker.inline.ack_log_failed",
                    message_id,
                    "Consumer group '%s' does not exist",
                    consumer_group,
                )
                return False

            if not self._validate_message_ownership(message_id, consumer_group):
                _log_safely(
                    logger.warning,
                    "broker.inline.ack_log_failed",
                    message_id,
                    "Message '%s' was not delivered to consumer group '%s'",
                    message_id,
                    consumer_group,
                )
                return False

            # A nacked message waits in the failed-message queue, outside the
            # in-flight set.
            if not self._is_in_flight_message(stream, consumer_group, message_id):
                if current_state == OperationState.NACKED:
                    if self._handle_nacked_message_for_ack(
                        stream, consumer_group, message_id
                    ):
                        _log_safely(
                            logger.debug,
                            "broker.inline.ack_log_failed",
                            message_id,
                            "Moved NACKed message '%s' back to in-flight for acknowledgment",
                            message_id,
                        )
                    else:
                        _log_safely(
                            logger.warning,
                            "broker.inline.ack_log_failed",
                            message_id,
                            "NACKed message '%s' not found in failed messages for consumer group '%s'",
                            message_id,
                            consumer_group,
                        )
                        return False
                else:
                    _log_safely(
                        logger.warning,
                        "broker.inline.ack_log_failed",
                        message_id,
                        "Message '%s' not found in in-flight status for consumer group '%s'",
                        message_id,
                        consumer_group,
                    )
                    return False

            self._store_operation_state(
                consumer_group, message_id, OperationState.ACKNOWLEDGED
            )
            self._remove_in_flight_message(stream, consumer_group, message_id)
            self._remove_retry_count(stream, consumer_group, message_id)
            self._remove_failed_message(stream, consumer_group, message_id)
            self._cleanup_message_ownership(message_id, consumer_group)

            _log_safely(
                logger.debug,
                "broker.inline.ack_log_failed",
                message_id,
                "Message '%s' acknowledged by consumer group '%s'",
                message_id,
                consumer_group,
            )

            return True

        except Exception:  # ack reports False on any failure and clears state; logged
            with contextlib.suppress(Exception):
                logger.exception(
                    "broker.inline.ack_failed", extra={"identifier": message_id}
                )
            self._clear_operation_state(consumer_group, message_id)
            return False

    @override
    @_locked
    def nack(self, stream: str, message_id: str, consumer_group: str) -> bool:
        """Schedule a message for redelivery after an exponential backoff.

        After ``max_retries`` retries the broker moves the message to
        ``{stream}:dlq``, or drops it when ``enable_dlq`` is off. A group a
        subscription owns has no such limit. Returns ``False`` when the group
        already acknowledged or nacked the message, when the message was not
        delivered to the group, and when the nack raises.
        """
        try:
            self._cleanup_expired_operation_states()

            current_state = self._get_operation_state(consumer_group, message_id)
            if current_state == OperationState.NACKED:
                _log_safely(
                    logger.debug,
                    "broker.inline.nack_log_failed",
                    message_id,
                    "Message '%s' already nacked by consumer group '%s' (idempotent)",
                    message_id,
                    consumer_group,
                )
                return False
            elif current_state == OperationState.ACKNOWLEDGED:
                _log_safely(
                    logger.warning,
                    "broker.inline.nack_log_failed",
                    message_id,
                    "Cannot nack message '%s' - already acknowledged by consumer group '%s'",
                    message_id,
                    consumer_group,
                )
                return False

            if not self._validate_consumer_group(consumer_group):
                _log_safely(
                    logger.warning,
                    "broker.inline.nack_log_failed",
                    message_id,
                    "Consumer group '%s' does not exist",
                    consumer_group,
                )
                return False

            if not self._validate_message_ownership(message_id, consumer_group):
                _log_safely(
                    logger.warning,
                    "broker.inline.nack_log_failed",
                    message_id,
                    "Message '%s' was not delivered to consumer group '%s'",
                    message_id,
                    consumer_group,
                )
                return False

            message_data = self._get_in_flight_message(
                stream, consumer_group, message_id
            )
            if not message_data:
                _log_safely(
                    logger.warning,
                    "broker.inline.nack_log_failed",
                    message_id,
                    "Message '%s' not found in in-flight status for consumer group '%s'",
                    message_id,
                    consumer_group,
                )
                return False

            _, message = message_data

            retry_count = self._get_retry_count(stream, consumer_group, message_id)
            new_retry_count = retry_count + 1

            group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
            if (
                new_retry_count <= self._max_retries
                or group_key in self._subscription_owned_groups
            ):
                return self._handle_nack_with_retry(
                    stream,
                    message_id,
                    consumer_group,
                    message,
                    retry_count,
                    new_retry_count,
                )
            else:
                return self._handle_nack_max_retries_exceeded(
                    stream, message_id, consumer_group, message, new_retry_count
                )

        except Exception:  # nack reports False on any failure and clears state; logged
            with contextlib.suppress(Exception):
                logger.exception(
                    "broker.inline.nack_failed", extra={"identifier": message_id}
                )
            self._clear_operation_state(consumer_group, message_id)
            return False

    def _handle_nack_with_retry(
        self,
        stream: str,
        identifier: str,
        consumer_group: str,
        message: dict[str, Any],
        retry_count: int,
        new_retry_count: int,
    ) -> bool:
        try:
            self._store_operation_state(
                consumer_group, identifier, OperationState.NACKED
            )
            self._remove_in_flight_message(stream, consumer_group, identifier)
            self._set_retry_count(stream, consumer_group, identifier, new_retry_count)

            # An owned stream's retry count has no bound. The multiplier is
            # configurable. Either can overflow the exponentiation. A zero delay
            # skips the exponentiation.
            if self._retry_delay <= 0:
                delay = 0.0
            else:
                try:
                    delay = min(
                        self._retry_delay * (self._backoff_multiplier**retry_count),
                        MAX_BACKOFF_DELAY,
                    )
                except OverflowError:
                    delay = MAX_BACKOFF_DELAY
            next_retry_time = time.time() + delay

            self._remove_failed_message(stream, consumer_group, identifier)
            self._store_failed_message(
                stream,
                consumer_group,
                identifier,
                message,
                new_retry_count,
                next_retry_time,
            )

            _log_safely(
                logger.debug,
                "broker.inline.nack_log_failed",
                identifier,
                "Message '%s' nacked, retry %d/%d in %.2fs",
                identifier,
                new_retry_count,
                self._max_retries,
                delay,
            )

            return True

        except Exception:  # retry setup reports False and clears state; logged
            with contextlib.suppress(Exception):
                logger.exception(
                    "broker.inline.nack_retry_failed", extra={"identifier": identifier}
                )
            self._clear_operation_state(consumer_group, identifier)
            return False

    def _handle_nack_max_retries_exceeded(
        self,
        stream: str,
        identifier: str,
        consumer_group: str,
        message: dict[str, Any],
        new_retry_count: int,
    ) -> bool:
        try:
            self._store_operation_state(
                consumer_group, identifier, OperationState.FAILED
            )

            # The DLQ write comes before the message leaves the in-flight set.
            # A write that raises then leaves the message for the timeout path
            # to expire again.
            if self._enable_dlq:
                self._store_dlq_message(
                    stream,
                    consumer_group,
                    identifier,
                    message,
                    "max_retries_exceeded",
                    new_retry_count,
                )

            self._remove_in_flight_message(stream, consumer_group, identifier)

            self._remove_retry_count(stream, consumer_group, identifier)
            self._remove_failed_message(stream, consumer_group, identifier)
            self._cleanup_message_ownership(identifier, consumer_group)

            # Logged after the cleanup, so a log handler that re-enters the
            # broker sees the message settled.
            _log_safely(
                logger.warning,
                "broker.inline.nack_log_failed",
                identifier,
                "Message '%s' moved to DLQ after %d retries"
                if self._enable_dlq
                else "Message '%s' discarded after %d retries",
                identifier,
                self._max_retries,
            )

            return True

        except Exception:  # discard step reports False and clears state; logged
            with contextlib.suppress(Exception):
                logger.exception(
                    "broker.inline.max_retries_failed", extra={"identifier": identifier}
                )
            self._clear_operation_state(consumer_group, identifier)
            return False

    def _requeue_failed_messages(self, stream: str, consumer_group: str) -> None:
        try:
            ready_messages = self._get_retry_ready_messages(stream, consumer_group)
            if ready_messages:
                self._requeue_messages(stream, consumer_group, ready_messages)
        except Exception:  # a failed requeue must not stop message reads; logged
            logger.exception(
                "broker.inline.requeue_failed",
                extra={"consumer_group": consumer_group, "stream": stream},
            )

    def _store_in_flight_message(
        self, stream: str, consumer_group: str, identifier: str, message: dict[str, Any]
    ) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        self._in_flight[group_key][identifier] = (
            identifier,
            message,
            time.time(),
        )

    def _remove_in_flight_message(
        self, stream: str, consumer_group: str, identifier: str
    ) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        if identifier in self._in_flight[group_key]:
            del self._in_flight[group_key][identifier]

    def _is_in_flight_message(
        self, stream: str, consumer_group: str, identifier: str
    ) -> bool:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        return identifier in self._in_flight[group_key]

    def _get_in_flight_message(
        self, stream: str, consumer_group: str, identifier: str
    ) -> tuple[str, dict[str, Any]] | None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        if identifier in self._in_flight[group_key]:
            identifier, message, _ = self._in_flight[group_key][identifier]
            return (identifier, message)
        return None

    def _store_operation_state(
        self, consumer_group: str, identifier: str, state: OperationState
    ) -> None:
        self._operation_states[consumer_group][identifier] = (state, time.time())

    def _get_operation_state(
        self, consumer_group: str, identifier: str
    ) -> OperationState | None:
        if identifier in self._operation_states[consumer_group]:
            state, timestamp = self._operation_states[consumer_group][identifier]
            if time.time() - timestamp < self._operation_state_ttl:
                return state
            else:
                del self._operation_states[consumer_group][identifier]
        return None

    def _clear_operation_state(self, consumer_group: str, identifier: str) -> None:
        if identifier in self._operation_states[consumer_group]:
            del self._operation_states[consumer_group][identifier]

    def _store_failed_message(
        self,
        stream: str,
        consumer_group: str,
        identifier: str,
        message: dict[str, Any],
        retry_count: int,
        next_retry_time: float,
    ) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        self._failed_messages[group_key].append(
            (identifier, message, retry_count, next_retry_time)
        )

    def _remove_failed_message(
        self, stream: str, consumer_group: str, identifier: str
    ) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        failed_messages = self._failed_messages[group_key]
        self._failed_messages[group_key] = [
            (msg_id, msg, retry_count, next_retry_time)
            for msg_id, msg, retry_count, next_retry_time in failed_messages
            if msg_id != identifier
        ]

    def _get_retry_ready_messages(
        self, stream: str, consumer_group: str
    ) -> list[tuple[str, dict[str, Any]]]:
        """Remove and return the group's failed messages whose retry time has come."""
        current_time = time.time()
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        failed_messages = self._failed_messages[group_key]

        ready_for_retry = []
        remaining_failed = []

        for identifier, message, retry_count, next_retry_time in failed_messages:
            if next_retry_time <= current_time:
                ready_for_retry.append((identifier, message))
            else:
                remaining_failed.append(
                    (identifier, message, retry_count, next_retry_time)
                )

        self._failed_messages[group_key] = remaining_failed

        return ready_for_retry

    def _store_dlq_message(
        self,
        stream: str,
        consumer_group: str,
        identifier: str,
        message: dict[str, Any],
        failure_reason: str,
        retry_count: int,
    ) -> None:
        """Publish a message to ``{stream}:dlq`` with a ``_dlq_metadata`` record.

        The record has the keys the engine writes when it dead-letters a
        message, except ``consumer``, plus ``failure_reason``.
        """
        dlq_message = {
            **message,
            "_dlq_metadata": {
                "original_stream": stream,
                "original_id": identifier,
                "consumer_group": consumer_group,
                "failure_reason": failure_reason,
                "failed_at": self.domain.clock.now().isoformat(),
                "retry_count": retry_count,
            },
        }
        self.publish(f"{stream}{DLQ_SUFFIX}", dlq_message)

    def _validate_consumer_group(self, consumer_group: str) -> bool:
        """Return whether ``consumer_group`` exists on any stream."""
        for group_key in self._consumer_groups:
            if group_key.endswith(f"{CONSUMER_GROUP_SEPARATOR}{consumer_group}"):
                return True
        return False

    def _validate_message_ownership(self, identifier: str, consumer_group: str) -> bool:
        """Return whether the broker delivered ``identifier`` to ``consumer_group``."""
        return (
            identifier in self._message_ownership
            and consumer_group in self._message_ownership[identifier]
        )

    def _cleanup_stale_messages(
        self, consumer_group: str, timeout_seconds: float
    ) -> None:
        """Hold or expire the group's messages in flight past ``timeout_seconds``."""
        current_time = time.time()
        cutoff_time = current_time - timeout_seconds

        group_suffix = f"{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        matching_group_keys = [
            group_key
            for group_key in self._in_flight
            if group_key.endswith(group_suffix)
        ]

        for group_key in matching_group_keys:
            # A stream name can contain the separator. Aggregate categories are
            # ``domain::aggregate``, and DLQ streams are ``{stream}:dlq``.
            # Splitting on the first separator would truncate the stream and
            # leave the message under a group key that no read uses.
            stream = group_key[: -len(group_suffix)]

            _cleanup_stale_group(
                self, group_key, stream, consumer_group, cutoff_time, current_time
            )

    def _get_retry_count(
        self, stream: str, consumer_group: str, identifier: str
    ) -> int:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        return self._retry_counts[group_key].get(identifier, 0)

    def _set_retry_count(
        self, stream: str, consumer_group: str, identifier: str, count: int
    ) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        self._retry_counts[group_key][identifier] = count

    def _remove_retry_count(
        self, stream: str, consumer_group: str, identifier: str
    ) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        if identifier in self._retry_counts[group_key]:
            del self._retry_counts[group_key][identifier]

    def _requeue_messages(
        self,
        stream: str,
        consumer_group: str,
        messages: list[tuple[str, dict[str, Any]]],
    ) -> None:
        """Queue ``messages`` to redeliver before the group's next unread message."""
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        self._redeliveries[group_key].extend(messages)

    def _cleanup_message_ownership(self, identifier: str, consumer_group: str) -> None:
        if identifier in self._message_ownership:
            if consumer_group in self._message_ownership[identifier]:
                del self._message_ownership[identifier][consumer_group]
            if not self._message_ownership[identifier]:
                del self._message_ownership[identifier]

    def _handle_nacked_message_for_ack(
        self, stream: str, consumer_group: str, identifier: str
    ) -> bool:
        try:
            group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
            failed_messages = self._failed_messages[group_key]

            for i, (msg_id, message, _retry_count, _next_retry_time) in enumerate(
                failed_messages
            ):
                if msg_id == identifier:
                    del failed_messages[i]
                    self._store_in_flight_message(
                        stream, consumer_group, identifier, message
                    )

                    return True

            return False
        except Exception:  # a failed nack lookup reports False; logged with traceback
            with contextlib.suppress(Exception):
                logger.exception(
                    "broker.inline.nack_handle_failed", extra={"identifier": identifier}
                )
            return False

    def _cleanup_expired_operation_states(self) -> None:
        current_time = time.time()
        cutoff_time = current_time - self._operation_state_ttl

        for consumer_group in list(self._operation_states.keys()):
            for identifier in list(self._operation_states[consumer_group].keys()):
                _state, timestamp = self._operation_states[consumer_group][identifier]
                if timestamp < cutoff_time:
                    del self._operation_states[consumer_group][identifier]

            if not self._operation_states[consumer_group]:
                del self._operation_states[consumer_group]

    @override
    @_locked
    def dlq_list(self, dlq_streams: list[str], limit: int = 100) -> list[DLQEntry]:
        entries = [
            parse_dlq_entry(dlq_stream, identifier, message)
            for dlq_stream in dlq_streams
            for identifier, message in self._messages.get(dlq_stream, [])
        ]
        return newest_failure_first(entries)[:limit]

    @override
    @_locked
    def dlq_get(self, dlq_stream: str, dlq_id: str) -> DLQEntry | None:
        for identifier, message in self._messages.get(dlq_stream, []):
            if identifier == dlq_id:
                return parse_dlq_entry(dlq_stream, identifier, message)
        return None

    @override
    @_locked
    def dlq_replay(self, dlq_stream: str, dlq_id: str, target_stream: str) -> bool:
        """Republish the entry without its ``_dlq_metadata``, then remove it."""
        for index, (identifier, message) in enumerate(
            self._messages.get(dlq_stream, [])
        ):
            if identifier == dlq_id:
                self.publish(target_stream, _without_dlq_metadata(message))
                self._remove_dlq_entries(dlq_stream, {index})
                _log_safely(
                    logger.info,
                    "broker.inline.dlq_replay_log_failed",
                    identifier,
                    "Replayed DLQ message '%s' to stream '%s'",
                    identifier,
                    target_stream,
                )
                return True
        return False

    @override
    @_locked
    def dlq_replay_all(self, dlq_stream: str, target_stream: str) -> int:
        """Republish every entry without its ``_dlq_metadata``, then remove it.

        When a publication raises, removes the entries published before it
        and keeps the rest in ``dlq_stream``.
        """
        published: set[int] = set()
        try:
            # ``publish`` only appends, so the indices stay valid even when
            # ``target_stream`` is ``dlq_stream``.
            for index, (_identifier, message) in enumerate(
                list(self._messages.get(dlq_stream, []))
            ):
                self.publish(target_stream, _without_dlq_metadata(message))
                published.add(index)
        finally:
            self._remove_dlq_entries(dlq_stream, published)
        return len(published)

    @override
    @_locked
    def dlq_purge(self, dlq_stream: str) -> int:
        entries = self._messages.get(dlq_stream, [])
        return self._remove_dlq_entries(dlq_stream, set(range(len(entries))))

    @override
    @_locked
    def dlq_trim(self, dlq_stream: str, older_than: datetime) -> int:
        """Remove the entries in ``dlq_stream`` that failed before ``older_than``.

        Keeps an entry whose ``_dlq_metadata.failed_at`` is missing, cannot be
        parsed, or has no time zone, since it cannot be compared with
        ``older_than``.

        Raises:
            TypeError: ``older_than`` is not a ``datetime``.
            ValueError: ``older_than`` has no time zone.
        """
        require_aware_cutoff(older_than)
        expired = {
            index
            for index, (_identifier, message) in enumerate(
                self._messages.get(dlq_stream, [])
            )
            if _failed_before(message, older_than)
        }
        return self._remove_dlq_entries(dlq_stream, expired)

    @override
    @_locked
    def dlq_depth(self, dlq_stream: str) -> int:
        return len(self._messages.get(dlq_stream, []))

    def _remove_dlq_entries(self, dlq_stream: str, indices: set[int]) -> int:
        """Delete the entries at ``indices`` from ``dlq_stream`` and return how many.

        For each consumer group that reads ``dlq_stream``, lowers its read
        position by the number of removed entries before it, so the group's
        next read returns the entry it would have read next. The group also
        forgets the removed entries it holds in flight or waiting for retry,
        so a later ``nack`` cannot put a removed entry back.
        """
        entries = self._messages.get(dlq_stream)
        if not entries or not indices:
            return 0

        removed_ids = {entries[index][0] for index in indices}
        self._messages[dlq_stream] = [
            entry for index, entry in enumerate(entries) if index not in indices
        ]
        for consumer_group in self._groups_reading(dlq_stream):
            group_key = f"{dlq_stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
            position = self._consumer_positions[group_key]
            self._consumer_positions[group_key] = position - sum(
                1 for index in indices if index < position
            )
            for identifier in removed_ids:
                self._forget_message(dlq_stream, consumer_group, identifier)
        return len(indices)

    def _groups_reading(self, stream: str) -> list[str]:
        """Return the names of the consumer groups created on ``stream``."""
        return [
            record["group"]
            for record in self._consumer_groups.values()
            if record["stream"] == stream
        ]

    def _forget_message(
        self, stream: str, consumer_group: str, identifier: str
    ) -> None:
        """Drop every record ``consumer_group`` keeps of ``identifier`` on ``stream``."""
        self._remove_in_flight_message(stream, consumer_group, identifier)
        self._remove_failed_message(stream, consumer_group, identifier)
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        self._redeliveries[group_key] = [
            entry for entry in self._redeliveries[group_key] if entry[0] != identifier
        ]
        self._remove_retry_count(stream, consumer_group, identifier)
        self._cleanup_message_ownership(identifier, consumer_group)
        self._clear_operation_state(consumer_group, identifier)

    @override
    @_locked
    def create_group(self, stream: str, consumer_group: str) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        if group_key not in self._consumer_groups:
            # The stream and the group are kept apart because either name can
            # contain the separator, so the key alone cannot be split back.
            self._consumer_groups[group_key] = {
                "stream": stream,
                "group": consumer_group,
                "consumers": set(),
                "created_at": time.time(),
            }

    @override
    @_locked
    def mark_subscription_owned(self, stream: str, consumer_group: str) -> None:
        group_key = f"{stream}{CONSUMER_GROUP_SEPARATOR}{consumer_group}"
        self._subscription_owned_groups.add(group_key)

    @override
    @_locked
    def consumer_groups(self) -> dict[str, ConsumerGroupInfo]:
        consumer_groups_info: dict[str, ConsumerGroupInfo] = {}

        for group_key, group_info in self._consumer_groups.items():
            _stream, consumer_group = group_key.rsplit(CONSUMER_GROUP_SEPARATOR, 1)

            if consumer_group not in consumer_groups_info:
                consumer_groups_info[consumer_group] = {
                    "name": consumer_group,
                    "consumer_count": len(group_info["consumers"]),
                    "pending": 0,
                    "consumers": [
                        {"name": consumer, "pending": 0}
                        for consumer in group_info["consumers"]
                    ],
                    "created_at": group_info["created_at"],
                }

            consumer_groups_info[consumer_group]["pending"] += len(
                self._in_flight[group_key]
            )

        return consumer_groups_info

    @override
    @_locked
    def clear(self) -> None:
        """Remove every message and consumer group.

        The subscription-owned marks stay. A live subscription sets its mark
        once, when it starts. Clearing the marks would restore the broker's
        nack limit for that subscription.
        """
        self._messages.clear()
        self._consumer_groups.clear()
        self._in_flight.clear()
        self._failed_messages.clear()
        self._redeliveries.clear()
        self._retry_counts.clear()
        self._consumer_positions.clear()
        self._message_ownership.clear()
        self._operation_states.clear()

    @override
    def ping(self) -> bool:
        return True

    @override
    @_locked
    def health(self) -> BrokerHealth:
        """Return message counts, consumer groups and configuration.

        The inline broker is in memory, so it always reports itself healthy.
        """
        total_messages = sum(len(messages) for messages in self._messages.values())

        total_in_flight = sum(len(in_flight) for in_flight in self._in_flight.values())

        total_failed = sum(len(failed) for failed in self._failed_messages.values())

        # Count the messages in the ``{stream}:dlq`` streams, which
        # ``total_messages`` also counts
        total_dlq = sum(
            len(messages)
            for stream, messages in self._messages.items()
            if stream.endswith(DLQ_SUFFIX)
        )

        streams = set(self._messages.keys())
        consumer_groups = set()
        for group_key in self._consumer_groups:
            if CONSUMER_GROUP_SEPARATOR in group_key:
                _, group_name = group_key.rsplit(CONSUMER_GROUP_SEPARATOR, 1)
                consumer_groups.add(group_name)

        # Rough sizes in bytes. In-flight, failed and DLQ messages carry extra
        # metadata.
        memory_estimate = (
            (total_messages - total_dlq) * 100
            + total_in_flight * 150
            + total_failed * 150
            + total_dlq * 150
        )

        return BrokerHealth(
            healthy=True,
            message_counts={
                "total_messages": total_messages,
                "in_flight": total_in_flight,
                "failed": total_failed,
                "dlq": total_dlq,
            },
            consumer_groups={
                "count": len(consumer_groups),
                "names": list(consumer_groups),
            },
            details={
                "streams": {"count": len(streams), "names": list(streams)},
                "memory_estimate_bytes": memory_estimate,
                "configuration": {
                    "max_retries": self._max_retries,
                    "retry_delay": self._retry_delay,
                    "message_timeout": self._message_timeout,
                    "enable_dlq": self._enable_dlq,
                },
            },
        )

    @override
    def get_connection(self) -> object:
        return None

    @override
    def reconnect(self) -> bool:
        return True


def _cleanup_stale_group(
    broker: InlineBroker,
    group_key: str,
    stream: str,
    consumer_group: str,
    cutoff_time: float,
    current_time: float,
) -> None:
    """Take the messages in flight since before ``cutoff_time`` out of flight."""
    owned = group_key in broker._subscription_owned_groups

    for identifier, (_msg_id, message, timestamp) in list(
        broker._in_flight[group_key].items()
    ):
        if timestamp < cutoff_time:
            if owned:
                _hold_stale_message(
                    broker,
                    group_key,
                    stream,
                    consumer_group,
                    identifier,
                    message,
                    current_time,
                )
            else:
                _expire_stale_message(
                    broker, stream, consumer_group, identifier, message
                )

            # Removed after the DLQ write, so a write that raises leaves the
            # message in flight for the next cleanup to expire again.
            del broker._in_flight[group_key][identifier]


def _hold_stale_message(
    broker: InlineBroker,
    group_key: str,
    stream: str,
    consumer_group: str,
    identifier: str,
    message: dict[str, Any],
    current_time: float,
) -> None:
    """Queue a timed-out message for a retry and keep its retry count.

    A subscription owns retries for the group, so the broker does not
    dead-letter the message.
    """
    retry_count = broker._retry_counts[group_key].get(identifier, 0)
    broker._remove_failed_message(stream, consumer_group, identifier)
    broker._store_failed_message(
        stream,
        consumer_group,
        identifier,
        message,
        retry_count,
        current_time,
    )


def _expire_stale_message(
    broker: InlineBroker,
    stream: str,
    consumer_group: str,
    identifier: str,
    message: dict[str, Any],
) -> None:
    if broker._enable_dlq:
        broker._store_dlq_message(
            stream,
            consumer_group,
            identifier,
            message,
            "timeout",
            broker._get_retry_count(stream, consumer_group, identifier),
        )
        _log_safely(
            logger.warning,
            "broker.inline.timeout_log_failed",
            identifier,
            "Message '%s' moved to DLQ due to timeout",
            identifier,
        )

    broker._remove_retry_count(stream, consumer_group, identifier)
    broker._cleanup_message_ownership(identifier, consumer_group)


def _without_dlq_metadata(message: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in message.items() if key != "_dlq_metadata"}


def _failed_before(message: dict[str, Any], older_than: datetime) -> bool:
    """Return ``True`` when the message's ``failed_at`` is earlier than ``older_than``.

    Returns ``False`` when the message has no usable ``failed_at``.
    """
    failed_time = failure_time(dlq_metadata(message).get("failed_at"))
    return failed_time is not None and failed_time < older_than


def register() -> None:
    """Register the inline broker as ``inline``.

    The broker needs no external package.
    """
    brokers.register("inline", "protean.adapters.broker.inline.InlineBroker")


_PORT_CHECK: type[BrokerPort] = InlineBroker
_DLQ_PORT_CHECK: type[DeadLetterQueuePort] = InlineBroker
