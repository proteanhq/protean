"""Observatory API that merges handler registry data, subscription status and trace metrics."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Path, Query
from fastapi.responses import JSONResponse

from protean.server._redis import redis_client
from protean.server.subscription_status import (
    SubscriptionStatus,
    collect_subscription_statuses,
)
from protean.server.tracing import TRACE_STREAM, decode_trace, trace_number

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.domain.registry import DomainRecord

logger = logging.getLogger(__name__)

# ``api.py`` and ``processes.py`` define the same map. The copies must match.
_WINDOW_MS = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "24h": 24 * 60 * 60 * 1000,
    "7d": 7 * 24 * 60 * 60 * 1000,
}

_ERROR_EVENTS = {"handler.failed", "message.dlq"}

_THROUGHPUT_BUCKET_S = 10


def _get_redis(domains: list[Domain]) -> Any:
    """Return the Redis client of the first domain whose default broker has one, or ``None``.

    The return type is ``Any`` because the optional ``redis`` package cannot be
    imported at module scope.
    """
    for d in domains:
        try:
            with d.domain_context():
                broker = d.brokers.get("default")
                client = redis_client(broker)
                if client is not None:
                    return client
        except Exception:  # One broken domain must not stop the search for Redis.
            logger.debug(
                "Could not get the Redis broker of domain %s", d.name, exc_info=True
            )
            continue
    return None


def _decode_stream_id(stream_id: bytes | str) -> str:
    if isinstance(stream_id, bytes):
        return stream_id.decode("utf-8")
    return str(stream_id)


def _extract_handled_messages(handler_cls: type) -> list[str]:
    """Return the short names of the message types in a handler class's ``_handlers`` map.

    A short name is the class part of the type string, such as ``OrderPlaced``
    from ``MyApp.OrderPlaced.v1``.
    """
    handlers_dict = getattr(handler_cls, "_handlers", None)
    if not handlers_dict:
        return []

    names: list[str] = []
    for type_key in sorted(handlers_dict.keys()):
        if type_key == "$any":
            continue
        parts = type_key.rsplit(".", 2)
        if len(parts) >= 2:
            names.append(parts[-2])
        else:
            names.append(type_key)
    return names


def _handler_type_label(class_type_value: str) -> str:
    mapping = {
        "EVENT_HANDLER": "event_handler",
        "COMMAND_HANDLER": "command_handler",
        "PROJECTOR": "projector",
        "SUBSCRIBER": "subscriber",
        "PROCESS_MANAGER": "process_manager",
    }
    return mapping.get(class_type_value, class_type_value.lower())


def _infer_aggregate(handler_cls: type) -> str | None:
    meta = getattr(handler_cls, "meta_", None)
    if meta is None:
        return None

    projector_for: type[Any] | None = getattr(meta, "projector_for", None)
    if projector_for:
        return projector_for.__name__

    part_of: type[Any] | None = getattr(meta, "part_of", None)
    if part_of:
        return part_of.__name__

    return None


def _infer_stream_categories(handler_cls: type, class_type: str) -> list[str]:
    meta = getattr(handler_cls, "meta_", None)
    if meta is None:
        return []

    if class_type in ("PROJECTOR", "PROCESS_MANAGER"):
        cats = getattr(meta, "stream_categories", None)
        if cats:
            return list(cats)

    cat = getattr(meta, "stream_category", None)
    if cat:
        return [cat]

    return []


def _handler_record_metadata(
    record: DomainRecord, class_type: str, domain_name: str
) -> dict[str, Any]:
    handler_cls = record.cls
    handler_type = _handler_type_label(class_type)

    if class_type == "SUBSCRIBER":
        # A subscriber has no ``_handlers`` map. Its stream is listed in place of message types.
        stream = getattr(handler_cls.meta_, "stream", None)
        handled = [stream] if stream else []
    else:
        handled = _extract_handled_messages(handler_cls)

    if class_type == "SUBSCRIBER":
        stream = getattr(handler_cls.meta_, "stream", None)
        stream_cats = [stream] if stream else []
    else:
        stream_cats = _infer_stream_categories(handler_cls, class_type)

    return {
        "name": record.name,
        "qualname": record.qualname,
        "type": handler_type,
        "domain": domain_name,
        "aggregate": _infer_aggregate(handler_cls),
        "stream_categories": stream_cats,
        "handled_messages": handled,
        "subscription": None,
        "metrics": None,
    }


def collect_handler_metadata(domains: list[Domain]) -> list[dict[str, Any]]:
    """Return one metadata dict per handler, read from the domain registries only.

    Each dict holds ``None`` under ``subscription`` and ``metrics``.
    """
    handlers: list[dict[str, Any]] = []

    registry_attrs = [
        ("event_handlers", "EVENT_HANDLER"),
        ("command_handlers", "COMMAND_HANDLER"),
        ("projectors", "PROJECTOR"),
        ("subscribers", "SUBSCRIBER"),
    ]

    for domain in domains:
        domain_name = domain.name
        for attr, class_type in registry_attrs:
            registry_dict = getattr(domain.registry, attr, {})
            handlers.extend(
                _handler_record_metadata(record, class_type, domain_name)
                for record in registry_dict.values()
            )

    return handlers


def merge_subscription_status(
    handlers: list[dict[str, Any]],
    domains: list[Domain],
) -> None:
    """Set the ``subscription`` entry of each handler dict in place.

    A projector or process manager gets lag, pending and DLQ totals across its
    stream subscriptions. A command handler gets the status of the command
    dispatcher for its stream, which every command handler on that stream shares.
    Any other handler gets the status of its one subscription.
    """
    all_statuses = _collect_all_statuses(domains)
    status_by_handler, command_stream_status = _index_statuses(all_statuses)

    for h in handlers:
        name = h["name"]
        handler_type = h["type"]

        if handler_type == "command_handler":
            _merge_command_handler_status(h, command_stream_status)
        elif handler_type in ("projector", "process_manager"):
            statuses = status_by_handler.get(name, [])
            if statuses:
                h["subscription"] = _aggregate_statuses(statuses)
        else:
            statuses = status_by_handler.get(name, [])
            if statuses:
                h["subscription"] = _subscription_dict(statuses[0])


def _collect_all_statuses(domains: list[Domain]) -> list[SubscriptionStatus]:
    all_statuses: list[SubscriptionStatus] = []
    for domain in domains:
        try:
            statuses = collect_subscription_statuses(domain)
            all_statuses.extend(statuses)
        except Exception as exc:  # noqa: BLE001 - one domain's failure must not stop the page
            logger.debug(
                "Failed to collect subscription statuses for %s: %r", domain.name, exc
            )
            continue
    return all_statuses


def _index_statuses(
    all_statuses: list[SubscriptionStatus],
) -> tuple[dict[str, list[SubscriptionStatus]], dict[str, SubscriptionStatus]]:
    """Return statuses grouped by handler name, and command dispatcher statuses by stream category."""
    status_by_handler: dict[str, list[SubscriptionStatus]] = defaultdict(list)

    command_stream_status: dict[str, SubscriptionStatus] = {}

    for s in all_statuses:
        if s.name.startswith("commands:"):
            stream_cat = s.name.split(":", 1)[1]
            command_stream_status[stream_cat] = s
        else:
            status_by_handler[s.handler_name].append(s)

    return status_by_handler, command_stream_status


def _subscription_dict(s: SubscriptionStatus) -> dict[str, Any]:
    return {
        "status": s.status,
        "lag": s.lag,
        "lag_seconds": s.lag_seconds,
        "pending": s.pending,
        "dlq_depth": s.dlq_depth,
        "consumer_count": s.consumer_count,
        "subscription_type": s.subscription_type,
    }


def _merge_command_handler_status(
    h: dict[str, Any], command_stream_status: dict[str, SubscriptionStatus]
) -> None:
    for cat in h.get("stream_categories", []):
        if cat in command_stream_status:
            h["subscription"] = _subscription_dict(command_stream_status[cat])
            break


def _aggregate_statuses(statuses: list[SubscriptionStatus]) -> dict[str, Any]:
    """Combine a non-empty list of one handler's subscription statuses into one dict."""
    total_lag = 0
    total_pending = 0
    total_dlq = 0
    total_consumers = 0
    # ``lag_seconds`` is a wall-clock gap, so the result takes the largest value.
    # A sum would overstate it.
    max_lag_seconds: float | None = None
    worst_status = "ok"
    sub_type = statuses[0].subscription_type

    for s in statuses:
        if s.lag is not None:
            total_lag += s.lag
        if s.lag_seconds is not None:
            max_lag_seconds = (
                s.lag_seconds
                if max_lag_seconds is None
                else max(max_lag_seconds, s.lag_seconds)
            )
        total_pending += s.pending
        total_dlq += s.dlq_depth
        total_consumers = max(total_consumers, s.consumer_count)

        if s.status == "unknown":
            worst_status = "unknown"
        elif s.status == "lagging" and worst_status != "unknown":
            worst_status = "lagging"

    return {
        "status": worst_status,
        "lag": total_lag,
        "lag_seconds": max_lag_seconds,
        "pending": total_pending,
        "dlq_depth": total_dlq,
        "consumer_count": total_consumers,
        "subscription_type": sub_type,
    }


def _parse_handler_trace(
    fields: Mapping[Any, Any],
) -> tuple[dict[str, Any], str, str] | None:
    """Decode one trace stream entry into ``(trace, handler_name, event_type)``.

    Returns ``None`` when the entry does not decode, has no handler name, or
    its handler name or event type is not a string.
    """
    trace = decode_trace(fields)
    if trace is None:
        return None

    handler_name = trace.get("handler")
    event_type = trace.get("event", "")
    if not handler_name or not isinstance(handler_name, str):
        return None
    if not isinstance(event_type, str):
        return None
    return trace, handler_name, event_type


def _record_latency(entry: dict[str, Any], trace: dict[str, Any]) -> None:
    """Add a trace's numeric ``duration_ms``, if any, to the latency totals."""
    duration = trace_number(trace.get("duration_ms"))
    if duration is not None:
        entry["latency_sum"] += duration
        entry["latency_count"] += 1


def collect_per_handler_trace_metrics(
    redis_conn: Any,
    window_ms: int,
) -> dict[str, dict[str, Any]]:
    """Return trace metrics per handler name for the last ``window_ms`` milliseconds.

    The ``throughput`` list counts
    completions per 10-second bucket, up to 120 buckets. The result is empty
    when ``redis_conn`` is ``None`` or the read fails.
    """
    if redis_conn is None:
        return {}

    now_ms = int(time.time() * 1000)
    min_id = str(now_ms - window_ms)
    bucket_ms = _THROUGHPUT_BUCKET_S * 1000
    bucket_count = max(1, window_ms // bucket_ms)
    # Without the cap, a 7-day window returns 60,480 buckets.
    bucket_count = min(bucket_count, 120)

    try:
        raw_entries = redis_conn.xrange(TRACE_STREAM, min=min_id)
    except Exception as e:  # noqa: BLE001 - scrape: show no metrics when Redis fails
        logger.debug("Error reading trace stream for handler metrics: %s", e)
        return {}

    stats: dict[str, dict[str, Any]] = {}

    for stream_id, fields in raw_entries:
        parsed = _parse_handler_trace(fields)
        if parsed is None:
            continue
        trace, handler_name, event_type = parsed

        if handler_name not in stats:
            stats[handler_name] = {
                "processed": 0,
                "failed": 0,
                "latency_sum": 0.0,
                "latency_count": 0,
                "throughput": [0] * bucket_count,
            }

        entry = stats[handler_name]

        if event_type == "handler.completed":
            entry["processed"] += 1
            _record_latency(entry, trace)

            sid = _decode_stream_id(stream_id)
            ts_ms = int(sid.split("-")[0])
            bucket_idx = (ts_ms - (now_ms - window_ms)) // bucket_ms
            if 0 <= bucket_idx < bucket_count:
                entry["throughput"][int(bucket_idx)] += 1

        elif event_type in _ERROR_EVENTS:
            entry["failed"] += 1

    return _derive_handler_metrics(stats)


def _derive_handler_metrics(
    stats: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for handler_name, entry in stats.items():
        processed = entry["processed"]
        failed = entry["failed"]
        total = processed + failed
        error_rate = round((failed / total * 100), 2) if total > 0 else 0.0
        avg_latency = (
            round(entry["latency_sum"] / entry["latency_count"], 2)
            if entry["latency_count"] > 0
            else 0.0
        )

        result[handler_name] = {
            "processed": processed,
            "failed": failed,
            "error_rate": error_rate,
            "avg_latency_ms": avg_latency,
            "throughput": entry["throughput"],
        }

    return result


def collect_recent_messages(
    redis_conn: Any,
    handler_name: str,
    count: int = 20,
) -> list[dict[str, Any]]:
    """Return up to ``count`` of the newest traces of one handler, newest first.

    The function reads at most ``count * 5`` of the newest trace entries. It
    returns fewer than ``count`` traces when other handlers wrote most of those
    entries. The result is empty when
    ``redis_conn`` is ``None`` or the read fails.
    """
    if redis_conn is None:
        return []

    try:
        raw_entries = redis_conn.xrevrange(TRACE_STREAM, count=count * 5)
    except Exception as e:  # noqa: BLE001 - scrape: show no messages when Redis fails
        logger.debug("Error reading trace stream for recent messages: %s", e)
        return []

    messages: list[dict[str, Any]] = []
    for stream_id, fields in raw_entries:
        if len(messages) >= count:
            break
        trace = decode_trace(fields)
        if trace is None or trace.get("handler") != handler_name:
            continue

        trace["_stream_id"] = _decode_stream_id(stream_id)
        messages.append(trace)

    return messages


def _build_summary(handlers: list[dict[str, Any]]) -> dict[str, Any]:
    by_type: dict[str, int] = defaultdict(int)
    healthy = 0
    lagging = 0
    unknown = 0
    total_processed = 0
    total_errors = 0

    for h in handlers:
        by_type[h["type"]] += 1

        sub = h.get("subscription")
        if sub:
            status = sub.get("status", "unknown")
            if status == "ok":
                healthy += 1
            elif status == "lagging":
                lagging += 1
            else:
                unknown += 1
        else:
            unknown += 1

        metrics = h.get("metrics")
        if metrics:
            total_processed += metrics.get("processed", 0)
            total_errors += metrics.get("failed", 0)

    total = total_processed + total_errors
    error_rate = round((total_errors / total * 100), 2) if total > 0 else 0.0

    return {
        "total": len(handlers),
        "by_type": dict(by_type),
        "healthy": healthy,
        "lagging": lagging,
        "unknown": unknown,
        "total_processed": total_processed,
        "total_errors": total_errors,
        "error_rate": error_rate,
    }


def _invalid_window_response(window: str) -> JSONResponse:
    valid = ", ".join(_WINDOW_MS.keys())
    return JSONResponse(
        content={"error": f"Invalid window: {window}. Use {valid}."},
        status_code=400,
    )


def _list_handlers_response(domains: list[Domain], window: str) -> JSONResponse:
    window_ms = _WINDOW_MS.get(window)
    if window_ms is None:
        return _invalid_window_response(window)

    handlers = collect_handler_metadata(domains)

    try:
        merge_subscription_status(handlers, domains)
    except Exception:  # The list still renders without subscription status.
        logger.debug("Failed to merge subscription status", exc_info=True)

    redis_conn = _get_redis(domains)
    if redis_conn:
        try:
            trace_metrics = collect_per_handler_trace_metrics(redis_conn, window_ms)
            for h in handlers:
                h["metrics"] = trace_metrics.get(h["name"])
        except Exception:  # The list still renders without trace metrics.
            logger.debug("Failed to collect trace metrics", exc_info=True)

    summary = _build_summary(handlers)

    return JSONResponse(
        content={
            "handlers": handlers,
            "summary": summary,
            "window": window,
        }
    )


def _merge_handler_redis_data(
    handler: dict[str, Any],
    redis_conn: Any,
    name: str,
    window_ms: int,
    message_count: int,
) -> None:
    try:
        trace_metrics = collect_per_handler_trace_metrics(redis_conn, window_ms)
        handler["metrics"] = trace_metrics.get(name)
    except Exception:  # The handler still renders without trace metrics.
        logger.debug("Failed to collect trace metrics", exc_info=True)

    try:
        handler["recent_messages"] = collect_recent_messages(
            redis_conn, name, count=message_count
        )
    except Exception:  # The handler still renders with no recent messages.
        logger.debug("Failed to collect recent messages", exc_info=True)
        handler["recent_messages"] = []


def _handler_detail_response(
    domains: list[Domain], name: str, window: str, message_count: int
) -> JSONResponse:
    window_ms = _WINDOW_MS.get(window)
    if window_ms is None:
        return _invalid_window_response(window)

    handlers = collect_handler_metadata(domains)
    handler = None
    for h in handlers:
        if h["name"] == name:
            handler = h
            break

    if handler is None:
        return JSONResponse(
            content={"error": f"Handler '{name}' not found"},
            status_code=404,
        )

    try:
        merge_subscription_status([handler], domains)
    except Exception:  # The handler still renders without subscription status.
        logger.debug("Failed to merge subscription status", exc_info=True)

    redis_conn = _get_redis(domains)
    if redis_conn:
        _merge_handler_redis_data(handler, redis_conn, name, window_ms, message_count)
    else:
        handler["recent_messages"] = []

    return JSONResponse(
        content={
            "handler": handler,
            "window": window,
        }
    )


def create_handlers_router(domains: list[Domain]) -> APIRouter:
    """Return the router for the handlers API."""
    router = APIRouter()

    @router.get("/handlers")
    async def list_handlers(
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
    ) -> JSONResponse:
        """Return every handler with its trace metrics and subscription status, and a summary."""
        return _list_handlers_response(domains, window)

    @router.get("/handlers/{name}")
    async def handler_detail(
        name: str = Path(description="Handler class name"),
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
        message_count: int = Query(20, description="Number of recent messages"),
    ) -> JSONResponse:
        """Return one handler with its trace metrics, subscription status and recent messages."""
        return _handler_detail_response(domains, name, window, message_count)

    return router
