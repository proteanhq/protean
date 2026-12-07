"""Server-Sent Events (SSE) endpoint that streams message traces from Redis Pub/Sub."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from fnmatch import fnmatch
from typing import Any

from fastapi import Query, Request
from fastapi.responses import StreamingResponse

from protean.domain import Domain

from .._redis import redis_client
from ..tracing import TRACE_CHANNEL, decode_trace_payload

logger = logging.getLogger(__name__)


def create_sse_endpoint(
    domains: list[Domain],
) -> Callable[..., Awaitable[StreamingResponse]]:
    """Return the SSE route function.

    Args:
        domains: Domains to search, in order, for a Redis broker that carries the traces.
    """

    async def stream_events(
        request: Request,
        domain: str | None = Query(None, description="Filter by domain name"),
        stream: str | None = Query(None, description="Filter by stream category"),
        event: str | None = Query(
            None, description="Filter by event type (supports glob: handler.*)"
        ),
        type: str | None = Query(
            None, description="Filter by message type (supports glob)"
        ),
    ) -> StreamingResponse:
        """Stream message traces that pass the filters as SSE events."""
        return StreamingResponse(
            _trace_event_stream(
                request,
                domains,
                domain=domain,
                stream=stream,
                event=event,
                message_type=type,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return stream_events


async def _trace_event_stream(
    request: Request,
    domains: list[Domain],
    *,
    domain: str | None,
    stream: str | None,
    event: str | None,
    message_type: str | None,
) -> AsyncIterator[str]:
    """Yield SSE chunks for the traces on the trace channel that pass the filters.

    Yields one error event and stops when no domain has a Redis broker, or
    when a Redis call raises ``redis.exceptions.ConnectionError``, which
    covers an unreachable server and rejected credentials. Between messages
    it yields keepalive comments, and it stops when the client disconnects.
    """
    redis_conn = _first_redis_connection(domains)

    if not redis_conn:
        yield _format_sse({"error": "Redis not available"}, event_type="error")
        return

    # redis is an optional extra. A client exists, so the package is installed.
    import redis  # noqa: PLC0415

    pubsub = redis_conn.pubsub()
    try:
        pubsub.subscribe(TRACE_CHANNEL)

        while True:
            if await request.is_disconnected():
                break

            # The Redis call blocks, so it runs in a worker thread off the event loop.
            message = await asyncio.to_thread(
                pubsub.get_message,
                ignore_subscribe_messages=True,
                timeout=1.0,
            )

            chunk = _sse_chunk(message, domain, stream, event, message_type)
            # A trace that fails to decode or is filtered out yields nothing,
            # and the loop polls again at once.
            if chunk is None:
                continue
            yield chunk

            # Let other tasks on the event loop run between chunks.
            await asyncio.sleep(0.01)

    except redis.exceptions.ConnectionError as exc:
        logger.debug("Could not read trace channel: %s", exc)
        yield _format_sse({"error": "Redis not available"}, event_type="error")

    finally:
        _close_pubsub(pubsub)


def _close_pubsub(pubsub: Any) -> None:
    """Unsubscribe from the trace channel and close ``pubsub``, even when Redis is down."""
    import redis  # noqa: PLC0415

    try:
        # On a dropped connection redis-py connects again to unsubscribe, and fails.
        pubsub.unsubscribe(TRACE_CHANNEL)
    except redis.exceptions.ConnectionError as exc:
        logger.debug("Could not unsubscribe from trace channel: %s", exc)
    finally:
        pubsub.close()


def _first_redis_connection(domains: list[Domain]) -> Any:
    """Return the Redis client of the first domain whose default broker has one, or ``None``."""
    for d in domains:
        try:
            with d.domain_context():
                broker = d.brokers.get("default")
                client = redis_client(broker)
                if client is not None:
                    return client
        except Exception:  # One broken domain must not stop the stream.
            logger.debug(
                "Could not get the Redis broker of domain %s",
                d.name,
                exc_info=True,
            )
            continue
    return None


def _sse_chunk(
    message: Any,
    domain: str | None,
    stream: str | None,
    event: str | None,
    message_type: str | None,
) -> str | None:
    """Return the SSE chunk for one pub/sub poll result.

    A trace message becomes a trace event, or ``None`` when it fails to decode
    or a filter rejects it. An empty poll becomes a keepalive comment.
    """
    if message and message["type"] == "message":
        data = decode_trace_payload(message["data"])
        if data is None or not _passes_filters(
            data, domain, stream, event, message_type
        ):
            return None
        return _format_sse(data)

    # A reverse proxy such as nginx closes a connection that sends nothing for too long.
    return ": keepalive\n\n"


def _passes_filters(
    data: dict[str, Any],
    domain: str | None,
    stream: str | None,
    event: str | None,
    message_type: str | None,
) -> bool:
    """Return whether a decoded trace passes every filter that is set."""
    if domain and data.get("domain") != domain:
        return False
    if stream and data.get("stream") != stream:
        return False
    if event and not _matches(data.get("event", ""), event):
        return False
    return not message_type or _matches(data.get("message_type", ""), message_type)


def _matches(value: object, pattern: str) -> bool:
    return isinstance(value, str) and fnmatch(value, pattern)


def _format_sse(data: dict[str, Any], event_type: str = "trace") -> str:
    json_str = json.dumps(data, default=str)
    return f"event: {event_type}\ndata: {json_str}\n\n"
