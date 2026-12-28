"""REST endpoints that report the message pipeline as JSON for the Observatory dashboard.

External monitoring tools can call the endpoints as well.
"""

import json
import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from protean.domain import Domain
from protean.port.broker import BrokerCapabilities, DLQEntry, newest_failure_first
from protean.utils.dlq import collect_dlq_stream_brokers

from .._redis import redis_client
from ..tracing import TRACE_STREAM, decode_trace, trace_number

if TYPE_CHECKING:
    import redis

    from protean.infra.broker import Broker

logger = logging.getLogger(__name__)

_INTERNAL_STREAMS = {TRACE_STREAM}

_WINDOW_MS = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "24h": 24 * 60 * 60 * 1000,
    "7d": 7 * 24 * 60 * 60 * 1000,
}

_ERROR_EVENTS = {"handler.failed", "message.dlq"}

_SUCCESS_EVENTS = {"handler.completed", "message.handled"}

# Bucket widths in milliseconds. Each width splits its window into 25 to 31
# timeline buckets.
_TIMELINE_BUCKET_MS = {
    "5m": 10_000,
    "15m": 30_000,
    "1h": 120_000,
    "24h": 3_600_000,
    "7d": 21_600_000,
}

_WORKER_THROUGHPUT_WINDOW_S = 300
_WORKER_THROUGHPUT_BUCKET_S = 10

_WORKER_ACTIVE_THRESHOLD_MS = 5 * 60 * 1000
_WORKER_IDLE_THRESHOLD_MS = 30 * 60 * 1000


def _parse_worker_key(consumer_name: str) -> tuple[str, str]:
    """Return the (hostname, pid) of the worker that owns a consumer.

    A consumer name reads ``{ClassName}-{hostname}-{pid}-{random_hex}``. The
    class name has no hyphens, and a hostname or Docker container ID may have
    some. A name that does not match returns ``(consumer_name, "0")``.
    """
    parts = consumer_name.rsplit("-", 2)
    if len(parts) >= 3:
        prefix = parts[0]
        pid = parts[1]

        if pid.isdigit():
            first_hyphen = prefix.find("-")
            if first_hyphen != -1:
                hostname = prefix[first_hyphen + 1 :]
                return (hostname, pid)

    return (consumer_name, "0")


def _get_redis(domains: list[Domain]) -> "redis.Redis[Any] | None":
    """Return a Redis client from the first domain whose default broker has one, or None."""
    for d in domains:
        try:
            with d.domain_context():
                broker = d.brokers.get("default")
                client = redis_client(broker)
                if client is not None:
                    return client
        except Exception:
            logger.debug(
                "Could not get the Redis broker of domain %s", d.name, exc_info=True
            )
            continue
    return None


def _discover_streams(redis_conn: "redis.Redis[Any] | None") -> list[str]:
    """Return the sorted names of every application stream in Redis.

    The Observatory process subscribes to no streams, so the broker's
    ``_get_streams_to_check()`` returns an empty set. This function scans Redis
    for keys of type ``stream`` instead, and leaves out the trace stream.
    """
    if redis_conn is None:
        return []
    try:
        streams = []
        cursor = 0
        while True:
            cursor, keys = redis_conn.scan(cursor=cursor, count=200, _type="stream")
            for key in keys:
                name = key.decode("utf-8") if isinstance(key, bytes) else str(key)
                if name not in _INTERNAL_STREAMS:
                    streams.append(name)
            if cursor == 0:
                break
        return sorted(streams)
    except Exception as e:  # noqa: BLE001 - scrape: show no streams when Redis fails
        logger.debug(f"Error discovering streams from Redis: {e}")
        return []


def _outbox_status(domain: Domain) -> dict[str, Any]:
    try:
        with domain.domain_context():
            outbox_repo = domain._get_outbox_repo("default")
            counts = outbox_repo.count_by_status()
            return {"status": "ok", "counts": counts}
    except Exception:
        logger.exception(f"Error querying outbox for {domain.name}")
        return {"status": "error", "error": "Failed to query outbox"}


def _broker_health(domain: Domain) -> dict[str, Any]:
    try:
        with domain.domain_context():
            broker = domain.brokers.get("default")
            if broker is None:
                return {"status": "error", "error": "No default broker configured"}
            stats = broker.health()
            return {"status": "ok", **stats}
    except Exception:
        logger.exception(f"Error querying broker for {domain.name}")
        return {"status": "error", "error": "Failed to query broker health"}


def _broker_info(domain: Domain) -> dict[str, Any]:
    """Query broker consumer group info for a domain using the public port API."""
    try:
        with domain.domain_context():
            broker = domain.brokers.get("default")
            if broker is None:
                return {"status": "error", "error": "No default broker configured"}
            return {"status": "ok", "consumer_groups": broker._consumer_groups()}
    except Exception:
        logger.exception(f"Error querying broker info for {domain.name}")
        return {"status": "error", "error": "Failed to query broker info"}


def _decode_stream_id(stream_id: object) -> str:
    if isinstance(stream_id, bytes):
        return stream_id.decode("utf-8")
    return str(stream_id)


# redis-py 7.3.0 resolves ``xinfo_groups`` and ``xinfo_consumers`` to an untyped
# overload. Mypy --strict then reports ``no-untyped-call`` at every call site.
# These wrappers hold the one ``cast`` and return a concrete ``list[Any]``.
def _xinfo_groups(redis_conn: "redis.Redis[Any]", name: str) -> list[Any]:
    # A method bound to an ``Any`` variable skips the ``no-untyped-call`` check.
    # A ``type: ignore`` would depend on the mypy mode.
    xinfo: Any = redis_conn.xinfo_groups
    return cast("list[Any]", xinfo(name))


def _xinfo_consumers(
    redis_conn: "redis.Redis[Any]", name: str, groupname: str
) -> list[Any]:
    xinfo: Any = redis_conn.xinfo_consumers
    return cast("list[Any]", xinfo(name, groupname))


# Shorter than the dashboard's 5-second poll interval, so each poll reads fresh
# data. Requests that arrive together, such as several pollers after a window
# change, share one XRANGE scan.
_OVERVIEW_CACHE_TTL_S = 3.0

# Maps a window to its (stored-at time, overview body). Each router holds its
# own cache.
_OverviewCache = dict[str, tuple[float, dict[str, Any]]]


def _xinfo_field(entry: dict[Any, Any], key: str) -> Any:
    """Return ``key`` from an ``XINFO`` entry, whose keys may be str or bytes."""
    return entry.get(key) or entry.get(key.encode())


def _xinfo_name(entry: dict[Any, Any]) -> Any:
    """Return the ``name`` of an ``XINFO`` entry, decoded when it is bytes."""
    name = _xinfo_field(entry, "name")
    if isinstance(name, bytes):
        name = name.decode("utf-8")
    return name


def _xinfo_count(entry: dict[Any, Any], key: str) -> int:
    """Return a numeric ``XINFO`` field as an int, 0 when it is missing."""
    return int(_xinfo_field(entry, key) or 0)


def _redis_unavailable(content: dict[str, Any]) -> JSONResponse:
    return JSONResponse(content=content, status_code=503)


def _is_redis_down(exc: BaseException) -> bool:
    """Return whether ``exc`` is a ``redis.exceptions.ConnectionError``.

    redis-py raises it when it cannot reach the server, and also when the
    server rejects the client's credentials.
    """
    # redis is an optional extra. A Redis call raised ``exc``, so the package is installed.
    import redis  # noqa: PLC0415

    return isinstance(exc, redis.exceptions.ConnectionError)


def _health(domains: list[Domain]) -> JSONResponse:
    # Domains usually share infrastructure, so the endpoint reports the first
    # domain's broker.
    broker_stats = _broker_health(domains[0])

    broker_details = broker_stats.get("details", {})
    is_connected = broker_stats.get("connected", False)

    return JSONResponse(
        content={
            "status": broker_stats.get("status", "unhealthy"),
            "domains": [d.name for d in domains],
            "infrastructure": {
                "redis": {
                    "healthy": is_connected and broker_details.get("healthy", False),
                    "version": broker_details.get("redis_version", "unknown"),
                    "connected_clients": broker_details.get("connected_clients", 0),
                    "memory": broker_details.get("used_memory_human", "0B"),
                    "uptime_seconds": broker_details.get("uptime_in_seconds", 0),
                    "ops_per_sec": broker_details.get("instantaneous_ops_per_sec", 0),
                },
            },
        }
    )


def _outbox(domains: list[Domain]) -> JSONResponse:
    result: dict[str, Any] = {}
    for domain in domains:
        result[domain.name] = _outbox_status(domain)
    return JSONResponse(content=result)


def _read_stream_infos(
    redis_conn: "redis.Redis[Any]", stream_names: list[str]
) -> list[dict[str, Any]]:
    """Return the length and raw ``XINFO GROUPS`` entries of each readable stream.

    A stream whose length cannot be read is left out. A stream whose groups
    cannot be read has ``groups`` set to None.
    """
    infos: list[dict[str, Any]] = []
    for name in stream_names:
        try:
            length = redis_conn.xlen(name)
        except Exception:  # One unreadable stream must not fail the endpoint.
            logger.debug("Could not read stream %s", name, exc_info=True)
            continue
        groups: list[Any] | None
        try:
            groups = _xinfo_groups(redis_conn, name)
        except Exception:  # The stream keeps its length, without group data.
            logger.debug("Could not read groups of stream %s", name, exc_info=True)
            groups = None
        infos.append({"name": name, "length": length, "groups": groups})
    return infos


def _count_stream(
    info: dict[str, Any],
    message_counts: dict[str, int],
    consumer_groups: dict[str, dict[str, Any]] | None,
) -> None:
    """Add one stream's length and group pending counts to the running totals.

    When ``consumer_groups`` is given, each group is also recorded in it by name.
    """
    name = info["name"]
    try:
        message_counts["total_messages"] += info["length"]
        for g in info["groups"] or []:
            if isinstance(g, dict):
                # For /streams, the code reads the group name before the
                # pending count. When the name fails to decode, this group and
                # the stream's remaining groups go uncounted. /stats reads no
                # names.
                gname = None if consumer_groups is None else str(_xinfo_name(g))
                gpending = _xinfo_count(g, "pending")
                message_counts["in_flight"] += gpending
                if consumer_groups is not None:
                    consumer_groups[str(gname)] = {
                        "stream": name,
                        "pending": gpending,
                        "lag": _xinfo_count(g, "lag"),
                    }
    except Exception:  # A group entry that fails to decode stops this stream only.
        logger.debug("Could not decode groups of stream %s", name, exc_info=True)


def _build_message_counts(
    stream_infos: list[dict[str, Any]], with_groups: bool
) -> tuple[dict[str, int], dict[str, dict[str, Any]]]:
    """Return the message counts across ``stream_infos`` and their consumer groups.

    The consumer groups are empty unless ``with_groups`` is true.
    """
    message_counts = {"total_messages": 0, "in_flight": 0, "failed": 0, "dlq": 0}
    consumer_groups: dict[str, dict[str, Any]] = {}
    for info in stream_infos:
        _count_stream(info, message_counts, consumer_groups if with_groups else None)
    return message_counts, consumer_groups


def _read_streams(
    domains: list[Domain],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Return the application stream names and their stream infos."""
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return [], []
    stream_names = _discover_streams(redis_conn)
    return stream_names, _read_stream_infos(redis_conn, stream_names)


def _build_streams(
    stream_names: list[str], stream_infos: list[dict[str, Any]]
) -> dict[str, Any]:
    """Return the ``/streams`` body from the stream names and stream infos."""
    message_counts, consumer_groups = _build_message_counts(
        stream_infos, with_groups=True
    )
    return {
        "message_counts": message_counts,
        "streams": {"count": len(stream_names), "names": stream_names},
        "consumer_groups": consumer_groups,
    }


def _streams(domains: list[Domain]) -> JSONResponse:
    return JSONResponse(content=_build_streams(*_read_streams(domains)))


def _build_stats(
    outbox_data: dict[str, Any],
    stream_names: list[str],
    stream_infos: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return the ``/stats`` body from outbox statuses by domain and stream infos."""
    message_counts, _ = _build_message_counts(stream_infos, with_groups=False)
    return {
        "outbox": outbox_data,
        "message_counts": message_counts,
        "streams": {"count": len(stream_names), "names": stream_names},
    }


def _stats(domains: list[Domain]) -> JSONResponse:
    outbox_data: dict[str, Any] = {}
    for domain in domains:
        outbox_data[domain.name] = _outbox_status(domain)

    stream_names, stream_infos = _read_streams(domains)
    return JSONResponse(content=_build_stats(outbox_data, stream_names, stream_infos))


def _consumer_row(
    consumer: dict[Any, Any], group: str, stream_name: str
) -> dict[str, Any]:
    """Build one consumer row from an ``XINFO CONSUMERS`` entry."""
    return {
        "consumer_name": str(_xinfo_name(consumer)),
        "group": group,
        "stream": stream_name,
        "pending": _xinfo_count(consumer, "pending"),
        "idle_ms": _xinfo_count(consumer, "idle"),
    }


def _read_stream_consumers(
    redis_conn: "redis.Redis[Any]",
    stream_name: str,
    entries: list[tuple[str, str, list[Any]]],
) -> None:
    """Append the raw ``XINFO CONSUMERS`` entries of each group on one stream."""
    try:
        for g in _xinfo_groups(redis_conn, stream_name):
            if not isinstance(g, dict):
                continue
            gname = _xinfo_name(g)
            if not gname:
                continue
            try:
                consumers = _xinfo_consumers(redis_conn, stream_name, str(gname))
            except Exception:  # One unreadable group must not drop the others.
                logger.debug(
                    "Could not read consumers of group %s on stream %s",
                    gname,
                    stream_name,
                    exc_info=True,
                )
                continue
            entries.append((stream_name, str(gname), consumers))
    except Exception:  # One unreadable stream must not fail the endpoint.
        logger.debug("Could not read groups of stream %s", stream_name, exc_info=True)


def _read_consumers(redis_conn: "redis.Redis[Any]") -> list[tuple[str, str, list[Any]]]:
    """Return (stream, group, raw ``XINFO CONSUMERS`` entries) for every group read."""
    entries: list[tuple[str, str, list[Any]]] = []
    for stream_name in _discover_streams(redis_conn):
        _read_stream_consumers(redis_conn, stream_name, entries)
    return entries


def _build_consumer_rows(
    entries: list[tuple[str, str, list[Any]]],
) -> list[dict[str, Any]]:
    """Return a row per consumer in ``entries``.

    A consumer entry that fails to decode drops itself and the later consumers
    of its group.
    """
    rows: list[dict[str, Any]] = []
    for stream_name, group, consumers in entries:
        try:
            rows.extend(
                _consumer_row(c, group, stream_name)
                for c in consumers
                if isinstance(c, dict)
            )
        except Exception:  # A consumer entry that fails to decode stops its group only.
            logger.debug(
                "Could not decode consumers of group %s on stream %s",
                group,
                stream_name,
                exc_info=True,
            )
    return rows


def _build_consumers(entries: list[tuple[str, str, list[Any]]]) -> dict[str, Any]:
    """Return the ``/consumers`` body from (stream, group, consumer entries) tuples."""
    rows = _build_consumer_rows(entries)
    return {"consumers": rows, "count": len(rows)}


def _consumers(domains: list[Domain]) -> JSONResponse:
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable(
            {"consumers": [], "count": 0, "error": "Redis not available"}
        )

    return JSONResponse(content=_build_consumers(_read_consumers(redis_conn)))


def _new_worker(worker_id: str, hostname: str, pid: str) -> dict[str, Any]:
    """Return an empty worker record for the worker ``hostname``-``pid``."""
    return {
        "worker_id": worker_id,
        "hostname": hostname,
        "pid": int(pid) if pid.isdigit() else 0,
        "subscriptions": [],
        "subscription_count": 0,
        "total_pending": 0,
        "min_idle_ms": float("inf"),
        "_domains": set(),
        "_streams": set(),
    }


def _add_consumer_to_worker(w: dict[str, Any], consumer: dict[str, Any]) -> None:
    w["subscriptions"].append(consumer)
    w["subscription_count"] += 1
    w["total_pending"] += consumer["pending"]
    w["min_idle_ms"] = min(w["min_idle_ms"], consumer["idle_ms"])

    # A group name is a module path that starts with the domain package, such
    # as ``inventory.projections.inventory_level.InventoryLevelProjector``.
    # Groups under ``protean.`` belong to the command dispatcher.
    group = consumer["group"]
    if not group.startswith("protean."):
        engine_domain = group.split(".")[0]
        w["_domains"].add(engine_domain)
    w["_streams"].add(consumer["stream"])


def _group_workers(consumers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Group consumer rows by worker key (hostname, pid)."""
    worker_map: dict[str, dict[str, Any]] = {}
    for consumer in consumers:
        hostname, pid = _parse_worker_key(consumer["consumer_name"])
        worker_id = f"{hostname}-{pid}"
        if worker_id not in worker_map:
            worker_map[worker_id] = _new_worker(worker_id, hostname, pid)
        _add_consumer_to_worker(worker_map[worker_id], consumer)

    for w in worker_map.values():
        w["domain"] = ", ".join(sorted(w.pop("_domains")))
        w["streams"] = sorted(w.pop("_streams"))
    return worker_map


def _trace_worker_key(trace: dict[str, Any] | None) -> str | None:
    """Return the worker key of a ``handler.completed`` trace, else None."""
    if trace is None or trace.get("event") != "handler.completed":
        return None

    trace_worker_id = trace.get("worker_id")
    if not trace_worker_id or not isinstance(trace_worker_id, str):
        return None

    t_hostname, t_pid = _parse_worker_key(trace_worker_id)
    return f"{t_hostname}-{t_pid}"


def _read_worker_traces(redis_conn: "redis.Redis[Any]", now_ms: int) -> list[Any]:
    """Return the trace entries of the throughput window, or [] when the read fails."""
    min_id = str(now_ms - _WORKER_THROUGHPUT_WINDOW_S * 1000)
    try:
        raw_entries: list[Any] = redis_conn.xrange(TRACE_STREAM, min=min_id)
    except Exception:  # A failed trace read shows zero throughput.
        logger.debug("Could not read traces for worker throughput", exc_info=True)
        return []
    return raw_entries


def _worker_throughput(
    worker_ids: list[str], raw_entries: list[Any], now_ms: int
) -> dict[str, list[int]]:
    """Count each worker's completed handlers per bucket over the throughput window."""
    window_ms = _WORKER_THROUGHPUT_WINDOW_S * 1000
    bucket_ms = _WORKER_THROUGHPUT_BUCKET_S * 1000
    bucket_count = _WORKER_THROUGHPUT_WINDOW_S // _WORKER_THROUGHPUT_BUCKET_S

    throughput: dict[str, list[int]] = {}
    for wid in worker_ids:
        throughput[wid] = [0] * bucket_count

    for stream_id, fields in raw_entries:
        t_worker_id = _trace_worker_key(decode_trace(fields))
        if t_worker_id not in throughput:
            continue

        # A stream ID starts with its timestamp in milliseconds.
        sid = _decode_stream_id(stream_id)
        ts_ms = int(sid.split("-")[0])
        bucket_idx = (ts_ms - (now_ms - window_ms)) // bucket_ms
        if 0 <= bucket_idx < bucket_count:
            throughput[t_worker_id][bucket_idx] += 1

    return throughput


def _worker_status(total: int, min_idle_ms: float) -> str:
    """Return ``active``, ``idle`` or ``offline`` for a worker."""
    # A worker with recent throughput is active. Otherwise the idle time from
    # XINFO CONSUMERS sets the status.
    if total > 0 or min_idle_ms < _WORKER_ACTIVE_THRESHOLD_MS:
        return "active"
    if min_idle_ms < _WORKER_IDLE_THRESHOLD_MS:
        return "idle"
    return "offline"


def _build_workers(
    consumer_rows: list[dict[str, Any]], raw_entries: list[Any], now_ms: int
) -> dict[str, Any]:
    """Return the ``/workers`` body from consumer rows and the window's trace entries."""
    worker_map = _group_workers(consumer_rows)
    throughput = _worker_throughput(list(worker_map), raw_entries, now_ms)

    for wid, w in worker_map.items():
        counts = throughput[wid]
        total = sum(counts)
        w["throughput"] = {
            "window_seconds": _WORKER_THROUGHPUT_WINDOW_S,
            "bucket_seconds": _WORKER_THROUGHPUT_BUCKET_S,
            "counts": counts,
            "total": total,
        }
        w["status"] = _worker_status(total, w["min_idle_ms"])

    workers_list = sorted(
        worker_map.values(),
        key=lambda w: (w["domain"], w["status"] != "active", w["hostname"]),
    )

    return {
        "workers": workers_list,
        "count": len(workers_list),
        "timestamp": now_ms,
    }


def _workers(domains: list[Domain]) -> JSONResponse:
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable(
            {"workers": [], "count": 0, "error": "Redis not available"}
        )

    consumer_rows = _build_consumer_rows(_read_consumers(redis_conn))
    now_ms = int(time.time() * 1000)
    raw_entries = _read_worker_traces(redis_conn, now_ms)
    return JSONResponse(content=_build_workers(consumer_rows, raw_entries, now_ms))


def _add_outbox_depth(
    outbox_statuses: list[tuple[str, dict[str, Any]]], result: dict[str, Any]
) -> None:
    """Add each domain's outbox counts and pending total to ``result``."""
    for domain_name, outbox_data in outbox_statuses:
        if outbox_data.get("status") == "ok":
            counts = outbox_data["counts"]
            result["outbox"][domain_name] = counts
            result["totals"]["outbox_pending"] += counts.get("pending", 0)
            result["totals"]["outbox_pending"] += counts.get("processing", 0)


def _add_group_depths(
    info: dict[str, Any], stream_entry: dict[str, Any], totals: dict[str, Any]
) -> int:
    """Add each group's pending and lag on one stream, and return the max lag."""
    max_lag = 0
    try:
        for g in info["groups"] or []:
            if isinstance(g, dict):
                gpending = _xinfo_count(g, "pending")
                glag = _xinfo_count(g, "lag")
                stream_entry["consumer_groups"][str(_xinfo_name(g))] = {
                    "pending": gpending,
                    "lag": glag,
                }
                totals["consumer_pending"] += gpending
                max_lag = max(max_lag, glag)
    # A group entry that fails to decode stops this stream's groups. The stream
    # entry stays, with the groups before the failure.
    except Exception:
        logger.debug(
            "Could not decode groups of stream %s", info["name"], exc_info=True
        )
    return max_lag


def _build_queue_depth(
    outbox_statuses: list[tuple[str, dict[str, Any]]],
    stream_infos: list[dict[str, Any]],
    timestamp_ms: float,
) -> dict[str, Any]:
    """Return the ``/queue-depth`` body from outbox statuses and stream infos.

    ``outbox_statuses`` holds a (domain name, outbox status) pair per domain.
    """
    result: dict[str, Any] = {
        "timestamp": timestamp_ms,
        "outbox": {},
        "streams": {},
        "totals": {
            "outbox_pending": 0,
            "stream_depth": 0,
            "consumer_pending": 0,
        },
    }

    _add_outbox_depth(outbox_statuses, result)

    # stream_depth sums each stream's largest group lag, which is the
    # unconsumed backlog. XLEN would also count consumed messages.
    # consumer_pending counts messages delivered and not yet acknowledged.
    for info in stream_infos:
        stream_entry: dict[str, Any] = {
            "length": info["length"],
            "consumer_groups": {},
        }
        result["totals"]["stream_depth"] += _add_group_depths(
            info, stream_entry, result["totals"]
        )
        result["streams"][info["name"]] = stream_entry

    return result


def _queue_depth(domains: list[Domain]) -> JSONResponse:
    timestamp_ms = time.time() * 1000
    outbox_statuses = [(domain.name, _outbox_status(domain)) for domain in domains]
    _, stream_infos = _read_streams(domains)
    return JSONResponse(
        content=_build_queue_depth(outbox_statuses, stream_infos, timestamp_ms)
    )


def _trace_matches(trace: dict[str, Any], filters: dict[str, str | None]) -> bool:
    """Return whether ``trace`` equals every filter that has a value."""
    return all(not value or trace.get(key) == value for key, value in filters.items())


def _trace_fetch_count(count: int, message_id: str | None, has_filters: bool) -> int:
    """Return how many trace entries to read for a ``/traces`` request."""
    # Filtering drops entries, so a filtered read fetches three times the
    # count. A message's lifecycle events may be far apart, so a message_id
    # lookup reads the maximum.
    if message_id:
        fetch_count = 5000
    elif has_filters:
        fetch_count = count * 3
    else:
        fetch_count = count
    return min(fetch_count, 5000)


def _build_traces(
    raw_entries: list[Any], filters: dict[str, str | None], count: int
) -> dict[str, Any]:
    """Return the ``/traces`` body: the entries that match ``filters``, in input order.

    The list stops at ``count`` traces unless ``filters`` holds a ``message_id``.
    """
    message_id = filters.get("message_id")
    result: list[dict[str, Any]] = []
    for stream_id, fields in raw_entries:
        trace = decode_trace(fields)
        if trace is None or not _trace_matches(trace, filters):
            continue

        trace["_stream_id"] = _decode_stream_id(stream_id)
        result.append(trace)

        if not message_id and len(result) >= count:
            break

    return {"traces": result, "count": len(result)}


def _traces(
    domains: list[Domain],
    count: int,
    domain: str | None,
    stream: str | None,
    event: str | None,
    message_id: str | None,
) -> JSONResponse:
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable(
            {"traces": [], "count": 0, "error": "Redis not available"}
        )

    filters = {
        "domain": domain,
        "stream": stream,
        "event": event,
        "message_id": message_id,
    }
    has_filters = any(filters.values())

    try:
        raw_entries = redis_conn.xrevrange(
            TRACE_STREAM, count=_trace_fetch_count(count, message_id, has_filters)
        )
    except Exception as exc:
        if _is_redis_down(exc):
            logger.debug("Could not read trace stream: %s", exc)
            return _redis_unavailable(
                {"traces": [], "count": 0, "error": "Redis not available"}
            )
        logger.exception("Error reading trace stream")
        return JSONResponse(
            content={"traces": [], "count": 0, "error": "Failed to read traces"},
            status_code=500,
        )

    return JSONResponse(content=_build_traces(raw_entries, filters, count))


def _invalid_window(window: str) -> JSONResponse:
    """Return the 400 response for a window that is not in ``_WINDOW_MS``."""
    valid = ", ".join(_WINDOW_MS.keys())
    return JSONResponse(
        content={"error": f"Invalid window: {window}. Use {valid}."},
        status_code=400,
    )


def _timeline_buckets(
    now_ms: int, window_ms: int, bucket_ms: int
) -> dict[int, dict[str, int]]:
    """Return an empty bucket for every ``bucket_ms`` step of the window."""
    window_start = (now_ms - window_ms) // bucket_ms * bucket_ms
    buckets: dict[int, dict[str, int]] = {}
    t = window_start
    while t <= now_ms:
        buckets[t] = {"time_ms": t, "total": 0, "success": 0, "errors": 0}
        t += bucket_ms
    return buckets


def _add_to_bucket(
    buckets: dict[int, dict[str, int]],
    bucket_ms: int,
    stream_id: object,
    event_type: str,
) -> None:
    """Count one trace in the timeline bucket its stream ID falls in."""
    sid = _decode_stream_id(stream_id)
    ts_ms = int(sid.split("-")[0])
    bucket_key = ts_ms // bucket_ms * bucket_ms
    bucket = buckets.get(bucket_key)
    if bucket is not None:
        bucket["total"] += 1
        if event_type in _SUCCESS_EVENTS:
            bucket["success"] += 1
        elif event_type in _ERROR_EVENTS:
            bucket["errors"] += 1


def _overview_stats(
    raw_entries: list[Any], buckets: dict[int, dict[str, int]], bucket_ms: int
) -> dict[str, Any]:
    """Count events, errors and latency in one pass, filling ``buckets`` as well."""
    counts: dict[str, int] = {}
    error_count = 0
    total = 0
    latency_sum = 0.0
    latency_count = 0

    for stream_id, fields in raw_entries:
        trace = decode_trace(fields)
        if trace is None:
            continue

        event_type = trace.get("event", "unknown")
        if not isinstance(event_type, str):
            continue

        counts[event_type] = counts.get(event_type, 0) + 1
        total += 1
        if event_type in _ERROR_EVENTS:
            error_count += 1
        duration = trace_number(trace.get("duration_ms"))
        if event_type == "handler.completed" and duration is not None:
            latency_sum += duration
            latency_count += 1

        _add_to_bucket(buckets, bucket_ms, stream_id, event_type)

    error_rate = round((error_count / total * 100), 2) if total > 0 else 0.0
    avg_latency_ms = round(latency_sum / latency_count, 2) if latency_count > 0 else 0.0
    return {
        "counts": counts,
        "error_count": error_count,
        "error_rate": error_rate,
        "avg_latency_ms": avg_latency_ms,
        "total": total,
    }


def _build_overview(raw_entries: list[Any], window: str, now_ms: int) -> dict[str, Any]:
    """Return the ``/traces/overview`` body for the trace entries of ``window``."""
    window_ms = _WINDOW_MS[window]
    bucket_ms = _TIMELINE_BUCKET_MS[window]
    buckets = _timeline_buckets(now_ms, window_ms, bucket_ms)
    stats = _overview_stats(raw_entries, buckets, bucket_ms)

    return {
        "window": window,
        **stats,
        "bucket_ms": bucket_ms,
        "buckets": sorted(buckets.values(), key=lambda b: b["time_ms"]),
    }


def _traces_overview(
    domains: list[Domain], cache: _OverviewCache, window: str
) -> JSONResponse:
    window_ms = _WINDOW_MS.get(window)
    if window_ms is None:
        return _invalid_window(window)

    now = time.time()
    cached = cache.get(window)
    if cached and (now - cached[0]) < _OVERVIEW_CACHE_TTL_S:
        return JSONResponse(content=cached[1])

    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable({"error": "Redis not available"})

    now_ms = int(now * 1000)
    min_id = str(now_ms - window_ms)

    try:
        raw_entries = redis_conn.xrange(TRACE_STREAM, min=min_id)
    except Exception as exc:
        if _is_redis_down(exc):
            logger.debug("Could not read trace overview: %s", exc)
            return _redis_unavailable({"error": "Redis not available"})
        logger.exception("Error reading trace stream")
        return JSONResponse(content={"error": "Failed to read traces"}, status_code=500)

    result = _build_overview(raw_entries, window, now_ms)

    # Stamped after the scan, so a slow scan keeps the full cache lifetime.
    cache[window] = (time.time(), result)

    return JSONResponse(content=result)


def _overview_part(
    domains: list[Domain], cache: _OverviewCache, window: str, keys: tuple[str, ...]
) -> JSONResponse:
    """Return the ``keys`` of the overview body, or the overview's error response."""
    overview = _traces_overview(domains, cache, window)
    body = json.loads(bytes(overview.body).decode())
    if "error" in body:
        return overview
    return JSONResponse(content={key: body[key] for key in keys})


def _traces_stats(
    domains: list[Domain], cache: _OverviewCache, window: str
) -> JSONResponse:
    return _overview_part(
        domains,
        cache,
        window,
        ("window", "counts", "error_count", "error_rate", "avg_latency_ms", "total"),
    )


def _traces_timeline(
    domains: list[Domain], cache: _OverviewCache, window: str
) -> JSONResponse:
    return _overview_part(domains, cache, window, ("window", "bucket_ms", "buckets"))


def _failed_trace_range(
    window: str, start: str | None, end: str | None
) -> tuple[str, str] | JSONResponse:
    """Return the (min, max) stream IDs to read, or a 400 response."""
    if start and end:
        try:
            start_dt = datetime.fromisoformat(start)
            end_dt = datetime.fromisoformat(end)
            return (
                str(int(start_dt.timestamp() * 1000)),
                str(int(end_dt.timestamp() * 1000)),
            )
        except (ValueError, TypeError):
            return JSONResponse(
                content={"error": "Invalid date format. Use ISO 8601."},
                status_code=400,
            )

    window_ms = _WINDOW_MS.get(window)
    if window_ms is None:
        return _invalid_window(window)
    return str(int(time.time() * 1000) - window_ms), "+"


def _failed_traces(
    raw_entries: list[Any], filters: dict[str, str | None]
) -> list[dict[str, Any]]:
    """Return the failed and DLQ traces that match ``filters``, oldest first."""
    matches: list[dict[str, Any]] = []
    for stream_id, fields in raw_entries:
        trace = decode_trace(fields)
        if trace is None:
            continue

        event_type = trace.get("event", "")
        if not isinstance(event_type, str) or event_type not in _ERROR_EVENTS:
            continue

        if not _trace_matches(trace, filters):
            continue

        trace["_stream_id"] = _decode_stream_id(stream_id)
        matches.append(trace)
    return matches


def _traces_failed(
    domains: list[Domain],
    window: str,
    handler: str | None,
    message_type: str | None,
    limit: int,
    offset: int,
    start: str | None,
    end: str | None,
) -> JSONResponse:
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable(
            {"traces": [], "total_count": 0, "error": "Redis not available"}
        )

    id_range = _failed_trace_range(window, start, end)
    if isinstance(id_range, JSONResponse):
        return id_range
    min_id, max_id = id_range

    try:
        raw_entries = redis_conn.xrange(TRACE_STREAM, min=min_id, max=max_id)
    except Exception as exc:
        if _is_redis_down(exc):
            logger.debug("Could not read failed traces: %s", exc)
            return _redis_unavailable(
                {"traces": [], "total_count": 0, "error": "Redis not available"}
            )
        logger.exception("Error reading trace stream for failed traces")
        return JSONResponse(
            content={
                "traces": [],
                "total_count": 0,
                "error": "Failed to read traces",
            },
            status_code=500,
        )

    all_matches = _failed_traces(
        raw_entries, {"handler": handler, "message_type": message_type}
    )

    all_matches.reverse()
    total_count = len(all_matches)
    page = all_matches[offset : offset + limit]

    return JSONResponse(content={"traces": page, "total_count": total_count})


def _trace_detail(domains: list[Domain], stream_id: str) -> JSONResponse:
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable({"error": "Redis not available"})

    try:
        entries = redis_conn.xrange(TRACE_STREAM, min=stream_id, max=stream_id)
    except Exception as exc:
        if _is_redis_down(exc):
            logger.debug("Could not read trace %s: %s", stream_id, exc)
            return _redis_unavailable({"error": "Redis not available"})
        logger.exception(f"Error reading trace {stream_id}")
        return JSONResponse(content={"error": "Failed to read trace"}, status_code=500)

    if not entries:
        return JSONResponse(content={"error": "Trace not found"}, status_code=404)

    _, fields = entries[0]
    trace = decode_trace(fields)
    if trace is None:
        return JSONResponse(
            content={"error": "Failed to parse trace data"}, status_code=500
        )
    trace["_stream_id"] = stream_id
    return JSONResponse(content=trace)


def _delete_traces(domains: list[Domain]) -> JSONResponse:
    redis_conn = _get_redis(domains)
    if not redis_conn:
        return _redis_unavailable({"error": "Redis not available"})

    try:
        deleted = redis_conn.delete(TRACE_STREAM)
        return JSONResponse(content={"status": "ok", "deleted": bool(deleted)})
    except Exception as exc:
        if _is_redis_down(exc):
            logger.debug("Could not delete trace stream: %s", exc)
            return _redis_unavailable({"error": "Redis not available"})
        logger.exception("Error deleting trace stream")
        return JSONResponse(
            content={"error": "Failed to delete traces"}, status_code=500
        )


def _subscription_summary(statuses: list[Any]) -> dict[str, Any]:
    """Return the totals of a domain's subscription statuses."""
    return {
        "total": len(statuses),
        "ok": sum(1 for s in statuses if s.status == "ok"),
        "lagging": sum(1 for s in statuses if s.status == "lagging"),
        "unknown": sum(1 for s in statuses if s.status == "unknown"),
        "total_lag": sum(s.lag or 0 for s in statuses),
        "total_pending": sum(s.pending for s in statuses),
        "total_dlq": sum(s.dlq_depth for s in statuses),
    }


def _domain_subscriptions(domain: Domain) -> dict[str, Any]:
    """Return one domain's subscription statuses and summary, or an error status."""
    from protean.server.subscription_status import (  # noqa: PLC0415
        collect_subscription_statuses,
    )

    try:
        statuses = collect_subscription_statuses(domain)
        return {
            "status": "ok",
            "subscriptions": [s.to_dict() for s in statuses],
            "summary": _subscription_summary(statuses),
        }
    except Exception:  # One domain's error must not hide the others.
        logger.exception(f"Error collecting subscription status for {domain.name}")
        return {
            "status": "error",
            "error": "Failed to collect subscription status",
        }


def _subscriptions(domains: list[Domain]) -> JSONResponse:
    result: dict[str, Any] = {}
    for domain in domains:
        result[domain.name] = _domain_subscriptions(domain)
    return JSONResponse(content=result)


def _no_subscription(subscription: str) -> JSONResponse:
    """Return the 404 response for a stream category with no subscription."""
    return JSONResponse(
        content={"error": f"No subscription for '{subscription}'"},
        status_code=404,
    )


def _supports_dlq(broker: "Broker") -> bool:
    return BrokerCapabilities.DEAD_LETTER_QUEUE in broker.capabilities


def _dlq_sources(
    domain: Domain, subscription: str | None
) -> "list[tuple[str, Broker]] | None":
    """Return each DLQ stream of ``subscription``, or of every one, with its broker.

    Returns None when the domain has no default broker, or when no broker of the
    selected streams supports dead-letter queues. Returns an empty list when no
    stream is selected and the default broker supports them. Leaves out a stream on
    a broker without support, and logs a warning for it when other streams remain.
    """
    default_broker = domain.brokers.get("default")
    if default_broker is None:
        return None

    stream_brokers = collect_dlq_stream_brokers(domain, subscription)
    if not stream_brokers:
        return [] if _supports_dlq(default_broker) else None

    sources: list[tuple[str, Broker]] = []
    skipped: list[tuple[str, str]] = []
    for dlq_stream, broker_name in stream_brokers:
        broker = domain.brokers[broker_name]
        if _supports_dlq(broker):
            sources.append((dlq_stream, broker))
        else:
            skipped.append((dlq_stream, broker_name))

    if not sources:
        return None
    for dlq_stream, broker_name in skipped:
        logger.warning(
            "observatory.dlq_stream_skipped",
            extra={"dlq_stream": dlq_stream, "broker": broker_name},
        )
    return sources


def _dlq_entry_fields(entry: Any) -> dict[str, Any]:
    """Return the fields of a DLQ entry that the DLQ endpoints show."""
    return {
        "dlq_id": entry.dlq_id,
        "original_id": entry.original_id,
        "stream": entry.stream,
        "consumer_group": entry.consumer_group,
        "failure_reason": entry.failure_reason,
        "failed_at": entry.failed_at,
        "retry_count": entry.retry_count,
        "dlq_stream": entry.dlq_stream,
    }


def _dlq_entries(sources: "list[tuple[str, Broker]]") -> list[DLQEntry]:
    """Return the entries of every source stream, newest failure first.

    Raises the broker's error when the default broker fails, or when every broker
    fails. Otherwise leaves out the streams of a broker that fails, and logs a
    warning for that broker.
    """
    streams_by_broker: dict[Broker, list[str]] = {}
    for dlq_stream, broker in sources:
        streams_by_broker.setdefault(broker, []).append(dlq_stream)

    entries: list[DLQEntry] = []
    errors: dict[str, Exception] = {}
    for broker, dlq_streams in streams_by_broker.items():
        try:
            entries.extend(broker.dlq_list(dlq_streams, limit=10000))
        except Exception as exc:  # A named broker's error must not hide the others.
            if broker.name == "default":
                raise
            errors[broker.name] = exc

    if errors and len(errors) == len(streams_by_broker):
        raise next(iter(errors.values()))
    for broker_name, error in errors.items():
        logger.warning(
            "observatory.dlq_broker_failed",
            extra={"broker": broker_name},
            exc_info=error,
        )
    return newest_failure_first(entries)


def _dlq_list(
    domains: list[Domain], subscription: str | None, limit: int, offset: int
) -> JSONResponse:
    domain = domains[0]
    try:
        with domain.domain_context():
            if domain.brokers.get("default") is None:
                return JSONResponse(
                    content={"error": "No default broker configured"},
                    status_code=503,
                )

            # An empty filter lists every subscription.
            sources = _dlq_sources(domain, subscription or None)
            if sources is None:
                return JSONResponse(
                    content={"error": "Broker does not support DLQ"},
                    status_code=501,
                )

            if subscription and not sources:
                return _no_subscription(subscription)

            all_entries = _dlq_entries(sources)
            total_count = len(all_entries)
            page = all_entries[offset : offset + limit]

            return JSONResponse(
                content={
                    "entries": [_dlq_entry_fields(e) for e in page],
                    "total_count": total_count,
                }
            )
    except Exception:
        logger.exception("Error listing DLQ")
        return JSONResponse(
            content={"error": "Failed to list DLQ messages"},
            status_code=500,
        )


def _dlq_not_available() -> JSONResponse:
    """Return the 503 response for a missing default broker or no DLQ support."""
    return JSONResponse(content={"error": "DLQ not available"}, status_code=503)


def _dlq_not_found(dlq_id: str) -> JSONResponse:
    """Return the 404 response for a DLQ message that no DLQ stream holds."""
    return JSONResponse(
        content={"error": f"DLQ message '{dlq_id}' not found"},
        status_code=404,
    )


def _dlq_get(domains: list[Domain], dlq_id: str) -> JSONResponse:
    domain = domains[0]
    try:
        with domain.domain_context():
            sources = _dlq_sources(domain, None)
            if sources is None:
                return _dlq_not_available()

            for dlq_stream, broker in sources:
                entry = broker.dlq_get(dlq_stream, dlq_id)
                if entry:
                    payload = {
                        k: v for k, v in entry.payload.items() if k != "_dlq_metadata"
                    }
                    return JSONResponse(
                        content={**_dlq_entry_fields(entry), "payload": payload}
                    )

            return _dlq_not_found(dlq_id)
    except Exception:
        logger.exception("Error inspecting DLQ message")
        return JSONResponse(
            content={"error": "Failed to inspect DLQ message"},
            status_code=500,
        )


def _replay_entry(
    broker: Any, dlq_stream: str, dlq_id: str, target_stream: str
) -> JSONResponse:
    """Replay one DLQ message to ``target_stream`` and return the response."""
    if broker.dlq_replay(dlq_stream, dlq_id, target_stream):
        return JSONResponse(
            content={
                "status": "ok",
                "replayed": True,
                "target_stream": target_stream,
            }
        )
    return JSONResponse(content={"error": "Replay failed"}, status_code=500)


def _dlq_replay(domains: list[Domain], dlq_id: str) -> JSONResponse:
    domain = domains[0]
    try:
        with domain.domain_context():
            sources = _dlq_sources(domain, None)
            if sources is None:
                return _dlq_not_available()

            for dlq_stream, broker in sources:
                entry = broker.dlq_get(dlq_stream, dlq_id)
                if entry:
                    return _replay_entry(broker, dlq_stream, dlq_id, entry.stream)

            return _dlq_not_found(dlq_id)
    except Exception:
        logger.exception("Error replaying DLQ message")
        return JSONResponse(
            content={"error": "Failed to replay DLQ message"},
            status_code=500,
        )


def _dlq_replay_all(domains: list[Domain], subscription: str) -> JSONResponse:
    domain = domains[0]
    try:
        with domain.domain_context():
            sources = _dlq_sources(domain, subscription)
            if sources is None:
                return _dlq_not_available()
            if not sources:
                return _no_subscription(subscription)

            total = 0
            for dlq_stream, broker in sources:
                total += broker.dlq_replay_all(dlq_stream, subscription)

            return JSONResponse(
                content={
                    "status": "ok",
                    "replayed": total,
                    "target_stream": subscription,
                }
            )
    except Exception:
        logger.exception("Error replaying all DLQ messages")
        return JSONResponse(
            content={"error": "Failed to replay DLQ messages"},
            status_code=500,
        )


def _dlq_purge(domains: list[Domain], subscription: str) -> JSONResponse:
    domain = domains[0]
    try:
        with domain.domain_context():
            sources = _dlq_sources(domain, subscription)
            if sources is None:
                return _dlq_not_available()
            if not sources:
                return _no_subscription(subscription)

            total = 0
            for dlq_stream, broker in sources:
                total += broker.dlq_purge(dlq_stream)

            return JSONResponse(content={"status": "ok", "purged": total})
    except Exception:
        logger.exception("Error purging DLQ")
        return JSONResponse(
            content={"error": "Failed to purge DLQ"},
            status_code=500,
        )


def create_api_router(domains: list[Domain]) -> APIRouter:
    """Return the router that serves the Observatory REST API for ``domains``."""
    router = APIRouter()
    overview_cache: _OverviewCache = {}

    # Each route wraps a module-level function. FastAPI builds the operationId
    # from the route function's name and the description from its docstring.
    # `domains` stays out of the signature, or FastAPI would read it from the
    # query string.

    @router.get("/health")
    async def health() -> JSONResponse:
        """Infrastructure health check."""
        return _health(domains)

    @router.get("/outbox")
    async def outbox() -> JSONResponse:
        """Outbox status for all domains."""
        return _outbox(domains)

    @router.get("/streams")
    async def streams() -> JSONResponse:
        """Stream lengths and consumer group info."""
        return _streams(domains)

    @router.get("/consumers")
    async def consumers() -> JSONResponse:
        """Per-consumer breakdown across all streams and consumer groups.

        The response gives each consumer's pending count and idle time. The
        endpoint reads them with ``XINFO CONSUMERS`` for each stream and group.
        """
        return _consumers(domains)

    @router.get("/workers")
    async def workers() -> JSONResponse:
        """Engine worker (pod) overview with per-worker throughput sparklines.

        The endpoint groups the Redis consumers into workers by engine instance,
        keyed by hostname and pid. One worker is one engine process, and it can
        run several subscriptions. The throughput of each worker comes from the
        trace stream.
        """
        return _workers(domains)

    @router.get("/queue-depth")
    async def queue_depth() -> JSONResponse:
        """Queue depth snapshot for backpressure visualization.

        One response holds the outbox counts of each domain, the length of each
        stream, and the pending count and lag of each consumer group.
        """
        return _queue_depth(domains)

    @router.get("/stats")
    async def stats() -> JSONResponse:
        """Outbox status, stream message counts and stream names."""
        return _stats(domains)

    @router.get("/traces")
    async def traces(
        count: int = Query(200, ge=1, le=1000, description="Number of traces"),
        domain: str | None = Query(None, description="Filter by domain"),
        stream: str | None = Query(None, description="Filter by stream"),
        event: str | None = Query(None, description="Filter by event type"),
        message_id: str | None = Query(
            None, description="Filter by message ID (lifecycle lookup)"
        ),
    ) -> JSONResponse:
        """Recent trace history from the persisted Redis Stream."""
        return _traces(domains, count, domain, stream, event, message_id)

    @router.get("/traces/stats")
    async def traces_stats(
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
    ) -> JSONResponse:
        """Return aggregated trace statistics for a time window.

        The response holds the stats part of ``/traces/overview`` and shares its
        cache. The endpoint stays for backward compatibility.
        """
        return _traces_stats(domains, overview_cache, window)

    @router.get("/traces/timeline")
    async def traces_timeline(
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
    ) -> JSONResponse:
        """Pre-aggregated activity timeline buckets for the full time window.

        The response holds the timeline part of ``/traces/overview`` and shares
        its cache. The endpoint stays for backward compatibility.
        """
        return _traces_timeline(domains, overview_cache, window)

    @router.get("/traces/overview")
    async def traces_overview(
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
    ) -> JSONResponse:
        """Return trace stats and the timeline from one XRANGE scan.

        The response holds event counts, error rate, average latency and
        timeline buckets. The endpoint caches each window's result for 3
        seconds. A response can then be up to 3 seconds old.
        """
        return _traces_overview(domains, overview_cache, window)

    @router.get("/traces/failed")
    async def traces_failed(
        window: str = Query("5m", description="Time window: 5m, 15m, 1h, 24h, or 7d"),
        handler: str | None = Query(None, description="Filter by handler name"),
        message_type: str | None = Query(None, description="Filter by message type"),
        limit: int = Query(25, ge=1, le=200, description="Page size"),
        offset: int = Query(0, ge=0, description="Number of entries to skip"),
        start: str | None = Query(None, description="Custom range start (ISO 8601)"),
        end: str | None = Query(None, description="Custom range end (ISO 8601)"),
    ) -> JSONResponse:
        """Failed and DLQ traces filtered by time window.

        The endpoint returns only ``handler.failed`` and ``message.dlq`` trace
        events.
        """
        return _traces_failed(
            domains, window, handler, message_type, limit, offset, start, end
        )

    @router.get("/traces/{stream_id}")
    async def trace_detail(stream_id: str) -> JSONResponse:
        """Fetch a single trace event by its Redis stream ID."""
        return _trace_detail(domains, stream_id)

    @router.get("/subscriptions")
    async def subscriptions() -> JSONResponse:
        """Subscription lag status for all domains.

        The response gives the lag, pending count and DLQ depth of each
        subscription, and a summary for each domain.
        """
        return _subscriptions(domains)

    @router.get("/dlq")
    async def dlq_list(
        subscription: str | None = Query(None, description="Filter by stream category"),
        limit: int = Query(25, ge=1, le=200, description="Page size"),
        offset: int = Query(0, ge=0, description="Number of entries to skip"),
    ) -> JSONResponse:
        """List DLQ messages across all subscriptions."""
        return _dlq_list(domains, subscription, limit, offset)

    @router.get("/dlq/{dlq_id}")
    async def dlq_get(dlq_id: str) -> JSONResponse:
        """Inspect a single DLQ message with full payload."""
        return _dlq_get(domains, dlq_id)

    @router.post("/dlq/{dlq_id}/replay")
    async def dlq_replay(dlq_id: str) -> JSONResponse:
        """Replay a single DLQ message back to its original stream."""
        return _dlq_replay(domains, dlq_id)

    @router.post("/dlq/replay-all")
    async def dlq_replay_all(
        subscription: str = Query(..., description="Stream category (required)"),
    ) -> JSONResponse:
        """Replay all DLQ messages for a subscription."""
        return _dlq_replay_all(domains, subscription)

    @router.delete("/dlq")
    async def dlq_purge(
        subscription: str = Query(..., description="Stream category (required)"),
    ) -> JSONResponse:
        """Purge all DLQ messages for a subscription."""
        return _dlq_purge(domains, subscription)

    @router.delete("/traces")
    async def delete_traces() -> JSONResponse:
        """Clear all persisted trace history."""
        return _delete_traces(domains)

    return router
