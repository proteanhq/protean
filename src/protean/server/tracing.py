"""Message traces that the engine writes to Redis for the Observatory."""

import json
import logging
import math
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from protean.server._redis import redis_client
from protean.utils.globals import _domain_now

logger = logging.getLogger(__name__)

TRACE_CHANNEL = "protean:trace"

TRACE_STREAM = "protean:traces"

DEFAULT_TRACE_RETENTION_DAYS = 7

# Seconds between two checks for subscribers on the Pub/Sub channel.
_SUBSCRIBER_CHECK_TTL = 2.0


@dataclass
class MessageTrace:
    """Trace record of one processing stage of one message."""

    event: str
    """Stage name, such as ``"outbox.published"`` or ``"handler.completed"``."""

    domain: str
    stream: str
    """Stream name, such as ``"identity::customer"``."""

    message_id: str
    """Identifier of the domain event or command."""

    message_type: str
    """Message class name, such as ``"CustomerRegistered"``."""

    status: str
    """``"ok"``, ``"error"`` or ``"retry"``."""

    handler: str | None = None
    """Handler class name, such as ``"CustomerProjector"``."""

    duration_ms: float | None = None
    """Processing time, set on handler stages."""

    error: str | None = None
    metadata: dict[str, Any] | None = field(default_factory=dict)
    payload: dict[str, Any] | None = None
    """Data of the event or command."""

    worker_id: str | None = None
    """Subscription instance that processed the message."""

    correlation_id: str | None = None
    causation_id: str | None = None
    """Identifier of the parent message."""

    timestamp: str = ""
    """ISO 8601 time, set at creation when left empty."""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = _domain_now().isoformat()

    def to_json(self) -> str:
        """Return the trace as JSON, with ``str()`` for each value JSON cannot hold."""
        return json.dumps(asdict(self), default=str)


def decode_trace_payload(raw: object) -> dict[str, Any] | None:
    """Decode one JSON trace payload, given as bytes or str.

    Returns ``None`` when the payload is empty, is not UTF-8, is not JSON, or
    is JSON but not an object. The caller skips such an entry. Inside
    ``json.loads``, an integer longer than Python's digit limit raises
    ``ValueError``. Nesting past the recursion limit raises ``RecursionError``.
    Both count as not JSON.
    """
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(raw, str) or not raw:
        return None
    try:
        trace = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return trace if isinstance(trace, dict) else None


def trace_number(value: object) -> float | None:
    """Return a numeric trace value as a finite float, or ``None``.

    A number or a numeric string such as ``"12.5"`` counts. A bool does not,
    though Python treats it as an int. Infinity and NaN return ``None``,
    because a JSON response cannot carry them.
    """
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def decode_trace(fields: Mapping[Any, Any]) -> dict[str, Any] | None:
    """Decode the trace held in the fields of one trace stream entry.

    The trace is the JSON string under the ``data`` field. Redis returns the
    field name as bytes or as str, depending on how the client decodes
    responses. Returns ``None`` for an entry with no usable trace.
    """
    return decode_trace_payload(fields.get(b"data") or fields.get("data"))


class TraceEmitter:
    """Publish ``MessageTrace`` events to Redis.

    The engine holds one emitter and passes it to ``OutboxProcessor`` and
    ``StreamSubscription``. The emitter writes each trace to two places:

    - The Pub/Sub channel ``protean:trace`` sends traces to SSE clients in real
      time. The emitter checks ``PUBSUB NUMSUB`` and skips the publish when
      nobody is listening.
    - The Redis Stream ``protean:traces`` keeps a time-bounded history for the
      dashboard. The emitter writes every trace while persistence is on
      (``trace_retention_days > 0``). ``MINID`` trimming keeps entries for the
      configured number of days.

    When nobody is listening and persistence is off, the emitter does no work
    and serializes nothing. The Observatory server subscribes to the channel and
    reads the stream.

    Args:
        domain: Domain whose default broker supplies the Redis client.
        trace_retention_days: Days the stream keeps a trace. Zero or less turns
            persistence off.
    """

    def __init__(
        self, domain: Any, trace_retention_days: int = DEFAULT_TRACE_RETENTION_DAYS
    ) -> None:
        self._domain = domain
        self._domain_name = domain.name
        # The type is ``Any`` because the client comes from an optional adapter
        # with no type stubs. The client arrives through an untyped ``domain``
        # object.
        self._redis: Any = None
        self._has_subscribers = False
        self._last_subscriber_check = 0.0
        self._initialized = False

        self._persist = trace_retention_days > 0
        self._retention_ms = trace_retention_days * 86_400_000

    def _ensure_initialized(self) -> bool:
        """Return whether a Redis client from the default broker is available.

        Only the first call tries to connect. Later calls return its result.
        """
        if self._initialized:
            return self._redis is not None

        self._initialized = True
        try:
            broker = self._domain.brokers.get("default")
            self._redis = redis_client(broker)
            if self._redis is not None:
                return True
        except Exception as e:  # noqa: BLE001 - tracing must never break the engine
            logger.debug(f"TraceEmitter: Redis not available ({e})")

        return False

    def _check_subscribers(self) -> bool:
        """Return whether anyone subscribes to the trace channel.

        The answer is cached for ``_SUBSCRIBER_CHECK_TTL`` seconds.
        """
        now = time.monotonic()
        if now - self._last_subscriber_check < _SUBSCRIBER_CHECK_TTL:
            return self._has_subscribers

        self._last_subscriber_check = now

        if not self._ensure_initialized():
            self._has_subscribers = False
            return False

        try:
            # The result is a list of ``(channel, count)`` pairs.
            result = self._redis.pubsub_numsub(TRACE_CHANNEL)
            count = result[0][1] if result else 0
            self._has_subscribers = count > 0
        except Exception as e:  # noqa: BLE001 - tracing must never break the engine
            logger.debug(f"TraceEmitter: subscriber check failed ({e})")
            self._has_subscribers = False

        return self._has_subscribers

    def emit(
        self,
        event: str,
        stream: str,
        message_id: str,
        message_type: str,
        status: str = "ok",
        handler: str | None = None,
        duration_ms: float | None = None,
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        worker_id: str | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
    ) -> None:
        """Publish a trace when a subscriber is listening or persistence is on."""
        has_subscribers = self._check_subscribers()

        if not has_subscribers and not self._persist:
            return

        # With persistence on, Redis may not be initialized yet, because
        # ``_check_subscribers`` returned a cached False.
        if not self._ensure_initialized():
            return

        try:
            trace = MessageTrace(
                event=event,
                domain=self._domain_name,
                stream=stream,
                message_id=message_id,
                message_type=message_type,
                status=status,
                handler=handler,
                duration_ms=duration_ms,
                error=error,
                metadata=metadata or {},
                payload=payload,
                worker_id=worker_id,
                correlation_id=correlation_id,
                causation_id=causation_id,
            )
            json_str = trace.to_json()

            if self._persist:
                # A retention longer than the time since the epoch gives a
                # negative minimum entry id (MINID), which Redis rejects. A MINID
                # of 0 keeps every entry.
                min_id = str(max(0, int(time.time() * 1000) - self._retention_ms))
                self._redis.xadd(
                    TRACE_STREAM,
                    {"data": json_str},
                    minid=min_id,
                    approximate=True,
                )

            if has_subscribers:
                self._redis.publish(TRACE_CHANNEL, json_str)
        except Exception as e:  # noqa: BLE001 - tracing must never break the engine
            logger.debug(f"TraceEmitter publish failed: {e}")
