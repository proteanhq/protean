"""Observatory API that reports process managers, their subscription status, trace metrics and instances."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Path, Query
from fastapi.responses import JSONResponse

from protean.server._redis import redis_client
from protean.server.subscription_status import collect_subscription_statuses
from protean.server.tracing import TRACE_STREAM, decode_trace, trace_number

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# ``api.py`` and ``handlers.py`` define the same map. The copies must match.
_WINDOW_MS = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "24h": 24 * 60 * 60 * 1000,
    "7d": 7 * 24 * 60 * 60 * 1000,
}

_ERROR_EVENTS = {"handler.failed", "message.dlq"}


def _get_redis(domains: list[Domain]) -> Any:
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
    """Return the short names of the message types in a process manager's ``_handlers`` map."""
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


def collect_pm_metadata(domains: list[Domain]) -> list[dict[str, Any]]:
    """Return one metadata dict per process manager, read from the domain registries only."""
    pms: list[dict[str, Any]] = []

    for domain in domains:
        registry_dict = getattr(domain.registry, "process_managers", {})
        for record in registry_dict.values():
            pm_cls = record.cls
            meta = getattr(pm_cls, "meta_", None)

            stream_category = getattr(meta, "stream_category", None) if meta else None
            stream_cats = list(getattr(meta, "stream_categories", []) if meta else [])

            pms.append(
                {
                    "name": record.name,
                    "qualname": record.qualname,
                    "type": "process_manager",
                    "domain": domain.name,
                    "stream_category": stream_category,
                    "stream_categories": stream_cats,
                    "handled_messages": _extract_handled_messages(pm_cls),
                    "instance_count": None,
                    "subscription": None,
                    "metrics": None,
                    # The instance lookup reads these two keys. The response drops them.
                    "_cls": pm_cls,
                    "_domain": domain,
                }
            )

    return pms


def merge_pm_subscription_status(
    pms: list[dict[str, Any]],
    domains: list[Domain],
) -> None:
    """Set the ``subscription`` entry of each process manager dict in place.

    The entry holds lag, pending and DLQ totals across the process manager's
    stream subscriptions.
    """
    all_statuses = _collect_all_statuses(domains)

    status_by_handler: dict[str, list[Any]] = defaultdict(list)
    for s in all_statuses:
        status_by_handler[s.handler_name].append(s)

    for pm in pms:
        name = pm["name"]
        statuses = status_by_handler.get(name, [])
        if statuses:
            pm["subscription"] = _aggregate_statuses(statuses)


def _collect_all_statuses(domains: list[Domain]) -> list[Any]:
    all_statuses = []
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


def _aggregate_statuses(statuses: list[Any]) -> dict[str, Any]:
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


def _parse_pm_trace(
    fields: Mapping[Any, Any], pm_names: set[str]
) -> tuple[dict[str, Any], str, str] | None:
    """Decode one trace stream entry into ``(trace, handler_name, event_type)``.

    Returns ``None`` when the entry does not decode, its handler is not one of
    ``pm_names``, or its event type is not a string.
    """
    trace = decode_trace(fields)
    if trace is None:
        return None

    handler_name = trace.get("handler")
    event_type = trace.get("event", "")
    if not isinstance(handler_name, str) or handler_name not in pm_names:
        return None
    if not isinstance(event_type, str):
        return None
    return trace, handler_name, event_type


def collect_pm_trace_metrics(
    redis_conn: Any,
    pm_names: set[str],
    window_ms: int,
) -> dict[str, dict[str, Any]]:
    """Return trace metrics per process manager name for the last ``window_ms`` milliseconds.

    The result is empty when ``redis_conn`` is ``None``, ``pm_names`` is empty,
    or the read fails.
    """
    if redis_conn is None or not pm_names:
        return {}

    now_ms = int(time.time() * 1000)
    min_id = str(now_ms - window_ms)

    try:
        raw_entries = redis_conn.xrange(TRACE_STREAM, min=min_id)
    except Exception as e:  # noqa: BLE001 - scrape: show no metrics when Redis fails
        logger.debug("Error reading trace stream for PM metrics: %s", e)
        return {}

    stats: dict[str, dict[str, Any]] = {}

    for _stream_id, fields in raw_entries:
        parsed = _parse_pm_trace(fields, pm_names)
        if parsed is None:
            continue
        trace, handler_name, event_type = parsed

        if handler_name not in stats:
            stats[handler_name] = {
                "processed": 0,
                "failed": 0,
                "latency_sum": 0.0,
                "latency_count": 0,
            }

        entry = stats[handler_name]

        if event_type == "handler.completed":
            entry["processed"] += 1
            duration = trace_number(trace.get("duration_ms"))
            if duration is not None:
                entry["latency_sum"] += duration
                entry["latency_count"] += 1

        elif event_type in _ERROR_EVENTS:
            entry["failed"] += 1

    return _derive_pm_metrics(stats)


def _derive_pm_metrics(stats: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for pm_name, entry in stats.items():
        processed = entry["processed"]
        failed = entry["failed"]
        total = processed + failed
        error_rate = round((failed / total * 100), 2) if total > 0 else 0.0
        avg_latency = (
            round(entry["latency_sum"] / entry["latency_count"], 2)
            if entry["latency_count"] > 0
            else 0.0
        )

        result[pm_name] = {
            "processed": processed,
            "failed": failed,
            "error_rate": error_rate,
            "avg_latency_ms": avg_latency,
        }

    return result


def get_pm_instance_count(domain: Domain, pm_cls: type) -> int | None:
    """Return the number of instance streams of a process manager in the event store.

    Returns ``None`` when the class has no stream category, the event store has
    no adapter, or the read fails.
    """
    meta = getattr(pm_cls, "meta_", None)
    if meta is None:
        return None

    stream_category = getattr(meta, "stream_category", None)
    if not stream_category:
        return None

    try:
        with domain.domain_context():
            store = domain.event_store
            if store._adapter is None:
                return None
            identifiers = store._stream_ids(stream_category)
            return len(identifiers)
    except Exception:  # The dashboard still renders without the count.
        logger.debug(
            "Failed to get instance count for %s", pm_cls.__name__, exc_info=True
        )
        return None


def get_pm_instances(
    domain: Domain, pm_cls: type, limit: int = 50
) -> list[dict[str, Any]]:
    """Return up to ``limit`` process manager instances, read from their event store streams.

    Each instance carries the state and completion flag of its last transition
    event. The function skips an empty or unreadable stream. The result is
    empty when the event store has no adapter or the read fails.
    """
    meta = getattr(pm_cls, "meta_", None)
    if meta is None:
        return []

    stream_category = getattr(meta, "stream_category", None)
    if not stream_category:
        return []

    try:
        with domain.domain_context():
            store = domain.event_store
            if store._adapter is None:
                return []
            identifiers = store._stream_ids(stream_category)
    except Exception:  # The view still renders without instances.
        logger.debug(
            "Failed to enumerate instances for %s",
            pm_cls.__name__,
            exc_info=True,
        )
        return []

    instances: list[dict[str, Any]] = []
    for instance_id in identifiers[:limit]:
        stream_name = f"{stream_category}-{instance_id}"
        try:
            with domain.domain_context():
                messages = list(store.read_all(stream_name))
        except Exception:  # The readable streams still appear when one stream fails.
            logger.debug("Failed to read stream %s", stream_name, exc_info=True)
            continue

        if not messages:
            continue

        last_msg = messages[-1]
        first_msg = messages[0]

        last_data = getattr(last_msg, "data", {}) or {}
        state = last_data.get("state", {})
        is_complete = last_data.get("is_complete", False)

        first_time = _extract_time(first_msg)
        last_time = _extract_time(last_msg)

        instances.append(
            {
                "instance_id": instance_id,
                "version": len(messages),
                "is_complete": is_complete,
                "state": state,
                "started_at": first_time,
                "last_activity": last_time,
                "event_count": len(messages),
            }
        )

    return instances


def _extract_time(message: Any) -> str | None:
    t = getattr(message, "time", None)
    if t is not None:
        return t.isoformat() if hasattr(t, "isoformat") else str(t)
    metadata = getattr(message, "metadata", None)
    if metadata and hasattr(metadata, "timestamp"):
        return (
            metadata.timestamp.isoformat()
            if hasattr(metadata.timestamp, "isoformat")
            else str(metadata.timestamp)
        )
    return None


def _build_summary(pms: list[dict[str, Any]]) -> dict[str, Any]:
    healthy = 0
    lagging = 0
    unknown = 0
    total_instances = 0
    total_processed = 0
    total_errors = 0

    for pm in pms:
        sub = pm.get("subscription")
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

        count = pm.get("instance_count")
        if count is not None:
            total_instances += count

        metrics = pm.get("metrics")
        if metrics:
            total_processed += metrics.get("processed", 0)
            total_errors += metrics.get("failed", 0)

    return {
        "total": len(pms),
        "total_instances": total_instances,
        "healthy": healthy,
        "lagging": lagging,
        "unknown": unknown,
        "total_processed": total_processed,
        "total_errors": total_errors,
    }


def _serialize_pm(pm: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in pm.items() if not k.startswith("_")}


def _list_processes_response(domains: list[Domain], window: str) -> JSONResponse:
    window_ms = _WINDOW_MS.get(window)
    if window_ms is None:
        valid = ", ".join(_WINDOW_MS.keys())
        return JSONResponse(
            content={"error": f"Invalid window: {window}. Use {valid}."},
            status_code=400,
        )

    pms = collect_pm_metadata(domains)

    try:
        merge_pm_subscription_status(pms, domains)
    except Exception:  # The list still renders without subscription status.
        logger.debug("Failed to merge PM subscription status", exc_info=True)

    redis_conn = _get_redis(domains)
    if redis_conn:
        _merge_pm_trace_metrics(pms, redis_conn, window_ms)

    _merge_pm_instance_counts(pms)

    summary = _build_summary(pms)

    return JSONResponse(
        content={
            "processes": [_serialize_pm(pm) for pm in pms],
            "summary": summary,
            "window": window,
        }
    )


def _merge_pm_trace_metrics(
    pms: list[dict[str, Any]], redis_conn: Any, window_ms: int
) -> None:
    pm_names = {pm["name"] for pm in pms}
    try:
        trace_metrics = collect_pm_trace_metrics(redis_conn, pm_names, window_ms)
        for pm in pms:
            pm["metrics"] = trace_metrics.get(pm["name"])
    except Exception:  # The list still renders without trace metrics.
        logger.debug("Failed to collect PM trace metrics", exc_info=True)


def _merge_pm_instance_counts(pms: list[dict[str, Any]]) -> None:
    for pm in pms:
        try:
            pm["instance_count"] = get_pm_instance_count(pm["_domain"], pm["_cls"])
        except Exception:  # One failed count must not break the list.
            logger.debug(
                "Failed to get instance count for %s", pm["name"], exc_info=True
            )


def _process_instances_response(
    domains: list[Domain], name: str, limit: int
) -> JSONResponse:
    pms = collect_pm_metadata(domains)
    target = None
    for pm in pms:
        if pm["name"] == name:
            target = pm
            break

    if target is None:
        return JSONResponse(
            content={"error": f"Process manager '{name}' not found"},
            status_code=404,
        )

    try:
        instances = get_pm_instances(target["_domain"], target["_cls"], limit=limit)
    except Exception:  # The view still renders without instances.
        logger.debug("Failed to get instances for %s", name, exc_info=True)
        instances = []

    total = get_pm_instance_count(target["_domain"], target["_cls"])

    return JSONResponse(
        content={
            "process": name,
            "instances": instances,
            "total": total if total is not None else len(instances),
        }
    )


def create_processes_router(domains: list[Domain]) -> APIRouter:
    """Return the router for the process managers API."""
    router = APIRouter()

    @router.get("/processes")
    async def list_processes(
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
    ) -> JSONResponse:
        """Return every process manager with its metrics, subscription status and instance count, and a summary."""
        return _list_processes_response(domains, window)

    @router.get("/processes/{name}/instances")
    async def process_instances(
        name: str = Path(description="Process Manager class name"),
        limit: int = Query(50, description="Maximum number of instances to return"),
    ) -> JSONResponse:
        """Return the instances of one process manager."""
        return _process_instances_response(domains, name, limit)

    return router
