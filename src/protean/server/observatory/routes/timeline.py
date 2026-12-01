"""Observatory API for event store messages in time order and their correlation chains."""

from __future__ import annotations

import logging
import time as _time
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from protean.infra.causation import (
    CausationNode,
    build_tree_from_group,
    load_correlation_group,
)
from protean.server._redis import redis_client
from protean.server.tracing import TRACE_STREAM, decode_trace, trace_number

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

_DEFAULT_LIMIT = 50
_MAX_LIMIT = 200


def _unique_store_domains(domains: list[Domain]) -> list[Domain]:
    """Return the first domain of each distinct event store.

    Domains that share one database would each return the same ``$all``
    messages. Each domain builds its own store object, so the function compares
    stores by database URI. An adapter with no URI is compared by identity, and
    a domain whose store cannot be read counts as distinct.
    """
    seen_stores: set[str] = set()
    unique: list[Domain] = []
    for domain in domains:
        try:
            adapter = domain.event_store._adapter
            # ``config`` is not an ``EventStorePort`` member, so a custom
            # adapter may not have it.
            config = getattr(adapter, "config", None) or {}
            store_key = config.get("database_uri", "")
            if not store_key:
                store_key = str(id(adapter))
        except Exception as exc:  # noqa: BLE001 - the store is set up from user config
            logger.debug(
                "Cannot read the event store of domain %s: %r", domain.name, exc
            )
            store_key = str(id(domain))
        if store_key not in seen_stores:
            seen_stores.add(store_key)
            unique.append(domain)
    return unique


def _domain_from_stream(stream: str | None) -> str | None:
    """Return the part of a stream name before ``::``, or ``None`` without ``::``.

    Protean writes many stream names with the domain name before ``::``, such as
    ``fulfillment::fulfillment-305d2c42``, ``<domain>::<aggregate>:command-<id>``
    and ``<domain>::<aggregate>-fact-<id>``.
    """
    if not stream or "::" not in stream:
        return None
    return stream.split("::")[0]


def _serialize_message(raw_msg: Mapping[str, Any], domain_name: str) -> dict[str, Any]:
    """Convert a raw event store message dict to a JSON-safe timeline entry."""
    metadata = raw_msg.get("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    headers = metadata.get("headers", {})
    if not isinstance(headers, dict):
        headers = {}
    domain_meta = metadata.get("domain", {})
    if not isinstance(domain_meta, dict):
        domain_meta = {}
    event_store_meta = metadata.get("event_store", {})
    if not isinstance(event_store_meta, dict):
        event_store_meta = {}

    return {
        "message_id": headers.get("id"),
        "type": raw_msg.get("type", headers.get("type")),
        "stream": raw_msg.get("stream_name", headers.get("stream")),
        "kind": domain_meta.get("kind"),
        "global_position": raw_msg.get(
            "global_position", event_store_meta.get("global_position")
        ),
        "position": raw_msg.get("position", event_store_meta.get("position")),
        "time": raw_msg["time"].isoformat()
        if raw_msg.get("time") and hasattr(raw_msg["time"], "isoformat")
        else str(raw_msg["time"])
        if raw_msg.get("time")
        else headers.get("time"),
        "correlation_id": domain_meta.get("correlation_id"),
        "causation_id": domain_meta.get("causation_id"),
        "domain": domain_name,
    }


def _serialize_message_detail(
    raw_msg: Mapping[str, Any], domain_name: str
) -> dict[str, Any]:
    summary = _serialize_message(raw_msg, domain_name)
    summary["data"] = raw_msg.get("data", {})
    summary["metadata"] = raw_msg.get("metadata", {})
    return summary


def _extract_message_id(msg: Mapping[str, Any]) -> str | None:
    metadata = msg.get("metadata")
    if not metadata or not isinstance(metadata, dict):
        return None
    headers = metadata.get("headers")
    if not headers or not isinstance(headers, dict):
        return None
    message_id: str | None = headers.get("id")
    return message_id


def _extract_stream_category(msg: Mapping[str, Any]) -> str:
    metadata = msg.get("metadata", {})
    if isinstance(metadata, dict):
        domain_meta = metadata.get("domain", {})
        if isinstance(domain_meta, dict):
            cat: str | None = domain_meta.get("stream_category")
            if cat:
                return cat

    stream: str = msg.get("stream_name", "")
    if stream:
        category, _, _ = stream.partition("-")
        return category
    return ""


def _extract_kind(msg: Mapping[str, Any]) -> str | None:
    metadata = msg.get("metadata", {})
    if isinstance(metadata, dict):
        domain_meta = metadata.get("domain", {})
        if isinstance(domain_meta, dict):
            return domain_meta.get("kind")
    return None


def _extract_event_type(msg: Mapping[str, Any]) -> str | None:
    return msg.get("type")


def _extract_aggregate_id(msg: Mapping[str, Any]) -> str | None:
    stream: str = msg.get("stream_name", "")
    if not stream:
        metadata = msg.get("metadata", {})
        if isinstance(metadata, dict):
            headers = metadata.get("headers", {})
            if isinstance(headers, dict):
                stream = headers.get("stream", "")

    if stream and "-" in stream:
        _, _, identifier = stream.partition("-")
        return identifier
    return None


def collect_all_events(
    domains: list[Domain],
    *,
    cursor: int = 0,
    limit: int = _DEFAULT_LIMIT,
    order: str = "asc",
    stream_category: str | None = None,
    event_type: str | None = None,
    aggregate_id: str | None = None,
    kind: str | None = None,
) -> tuple[list[dict[str, Any]], int | None]:
    """Return one page of timeline entries from the distinct event stores, and the next cursor.

    A cursor is a global position. The next cursor is ``None`` on the last page.
    """
    all_events = _read_timeline_messages(domains)

    all_events.sort(key=lambda x: x[0].get("global_position", 0))

    all_events = _apply_cursor(all_events, cursor, order)

    if order == "desc":
        all_events.reverse()

    filtered: list[dict[str, Any]] = []
    for msg, domain_name in all_events:
        if _matches_event_filters(msg, stream_category, event_type, aggregate_id, kind):
            filtered.append(_serialize_message(msg, domain_name))

    page = filtered[:limit]

    return page, _next_cursor(filtered, page, limit, order)


def _is_snapshot(stream: str, msg: Mapping[str, Any]) -> bool:
    return ":snapshot-" in stream or msg.get("type") == "SNAPSHOT"


def _timeline_messages(
    raw_messages: Sequence[Mapping[str, Any]], domain_name: str
) -> Iterator[tuple[Mapping[str, Any], str]]:
    """Yield each non-snapshot message with the domain it belongs to."""
    for msg in raw_messages:
        stream = msg.get("stream_name", "")
        if _is_snapshot(stream, msg):
            continue
        # The stream prefix names the right domain when several domains share
        # one MessageDB.
        yield msg, _domain_from_stream(stream) or domain_name


def _read_timeline_messages(
    domains: list[Domain],
) -> list[tuple[Mapping[str, Any], str]]:
    """Read ``(raw_msg, domain_name)`` pairs from every unique event store."""
    all_events: list[tuple[Mapping[str, Any], str]] = []

    for domain in _unique_store_domains(domains):
        try:
            with domain.domain_context():
                store = domain.event_store
                if store._adapter is None:
                    continue
                raw_messages = store._get_all_messages(limit=1_000_000)
                all_events.extend(_timeline_messages(raw_messages, domain.name))
        except Exception:  # One unreadable store must not empty the timeline.
            logger.debug("Failed to read events from %s", domain.name, exc_info=True)

    return all_events


def _apply_cursor(
    all_events: list[tuple[Mapping[str, Any], str]], cursor: int, order: str
) -> list[tuple[Mapping[str, Any], str]]:
    """Drop the messages on the far side of ``cursor`` for the given order."""
    if cursor > 0:
        if order == "desc":
            return [
                (msg, dn)
                for msg, dn in all_events
                if msg.get("global_position", 0) <= cursor
            ]
        return [
            (msg, dn)
            for msg, dn in all_events
            if msg.get("global_position", 0) >= cursor
        ]
    return all_events


def _matches_event_filters(
    msg: Mapping[str, Any],
    stream_category: str | None,
    event_type: str | None,
    aggregate_id: str | None,
    kind: str | None,
) -> bool:
    """Return True when the message passes every filter that is set."""
    if stream_category and _extract_stream_category(msg) != stream_category:
        return False
    if event_type and _extract_event_type(msg) != event_type:
        return False
    if aggregate_id and _extract_aggregate_id(msg) != aggregate_id:
        return False
    return not kind or _extract_kind(msg) == kind.upper()


def _next_cursor(
    filtered: list[dict[str, Any]],
    page: list[dict[str, Any]],
    limit: int,
    order: str,
) -> int | None:
    """Return the cursor of the next page, or None when ``page`` is the last."""
    next_cursor: int | None = None
    if len(filtered) > limit and page:
        last_pos = page[-1].get("global_position")
        if last_pos is not None:
            next_cursor = last_pos - 1 if order == "desc" else last_pos + 1
    return next_cursor


def find_event_by_id(domains: list[Domain], message_id: str) -> dict[str, Any] | None:
    """Return the full detail of the message with ``message_id``, or ``None`` when no store has it."""
    for domain in _unique_store_domains(domains):
        try:
            with domain.domain_context():
                store = domain.event_store
                if store._adapter is None:
                    continue
                raw_messages = store._get_all_messages(limit=1_000_000)

                for msg in raw_messages:
                    if _extract_message_id(msg) == message_id:
                        return _serialize_message_detail(msg, domain.name)
        except Exception:  # One failing store must not stop the search.
            logger.debug("Failed to search events in %s", domain.name, exc_info=True)

    return None


def collect_timeline_stats(domains: list[Domain]) -> dict[str, Any]:
    """Return summary statistics across the distinct event stores."""
    stats = _TimelineStats()

    for domain in _unique_store_domains(domains):
        try:
            with domain.domain_context():
                store = domain.event_store
                if store._adapter is None:
                    continue
                raw_messages = store._get_all_messages(limit=1_000_000)

                for msg in raw_messages:
                    _record_stats_message(stats, msg)
        except Exception:  # The stats still cover the other stores.
            logger.debug("Failed to collect stats from %s", domain.name, exc_info=True)

    return {
        "total_events": stats.total_events,
        "last_event_time": stats.last_event_time,
        "active_streams": len(stats.active_streams),
        "events_per_minute": _events_per_minute(stats),
    }


@dataclass
class _TimelineStats:
    """Running totals that ``collect_timeline_stats`` builds message by message."""

    total_events: int = 0
    active_streams: set[str] = field(default_factory=set)
    last_event_time: str | None = None
    last_event_datetime: datetime | None = None
    first_event_datetime: datetime | None = None


def _message_time(msg: Mapping[str, Any], stream: str) -> tuple[datetime, str] | None:
    """Return the message time as a datetime and as its original string.

    Returns None when the message has no time or the time cannot be parsed.
    """
    raw_time = msg.get("time")
    if not raw_time:
        return None
    if isinstance(raw_time, datetime):
        return raw_time, raw_time.isoformat()
    if isinstance(raw_time, str):
        try:
            msg_dt = datetime.fromisoformat(raw_time)
        except ValueError:
            logger.debug(
                "Skipping the time of a message in %s: %r is not ISO 8601",
                stream,
                raw_time,
            )
            return None
        return msg_dt, raw_time
    return None


def _record_stats_message(stats: _TimelineStats, msg: Mapping[str, Any]) -> None:
    """Add one raw message to ``stats``, skipping snapshot messages."""
    stream = msg.get("stream_name", "")
    if _is_snapshot(stream, msg):
        return

    stats.total_events += 1

    if stream:
        stats.active_streams.add(stream)

    parsed = _message_time(msg, stream)
    if parsed is None:
        return
    msg_dt, raw_time_str = parsed

    if stats.last_event_datetime is None or msg_dt > stats.last_event_datetime:
        stats.last_event_datetime = msg_dt
        stats.last_event_time = raw_time_str

    if stats.first_event_datetime is None or msg_dt < stats.first_event_datetime:
        stats.first_event_datetime = msg_dt


def _events_per_minute(stats: _TimelineStats) -> float | None:
    """Return the event rate between the first and last message, if measurable."""
    events_per_minute: float | None = None
    first_event_datetime = stats.first_event_datetime
    last_event_datetime = stats.last_event_datetime
    if first_event_datetime and last_event_datetime and stats.total_events > 1:
        # Subtracting an aware datetime from a naive one raises ``TypeError``.
        first = first_event_datetime.replace(tzinfo=None)
        last = last_event_datetime.replace(tzinfo=None)
        duration = (last - first).total_seconds()
        if duration > 0:
            events_per_minute = round(stats.total_events / (duration / 60), 2)
    return events_per_minute


def _parse_time_ms(time_val: Any) -> float | None:
    if time_val is None:
        return None
    if isinstance(time_val, datetime):
        return time_val.timestamp() * 1000
    if isinstance(time_val, str) and time_val:
        try:
            dt = datetime.fromisoformat(time_val)
            return dt.timestamp() * 1000
        except (ValueError, TypeError):
            return None
    return None


def _decorate_tree(
    root: CausationNode, traces_by_message_id: Mapping[str, Mapping[str, Any]]
) -> None:
    """Set each node's ``handler``, ``duration_ms`` and ``delta_ms``, in place.

    ``handler`` and ``duration_ms`` come from the node's entry in
    ``traces_by_message_id`` and stay ``None`` without one. ``delta_ms`` is the
    number of milliseconds since the parent's ``time``. It stays ``None`` on the root and
    when either time is missing or does not parse.
    """
    _decorate_node(root, None, traces_by_message_id)


def _decorate_node(
    node: CausationNode,
    parent_time_ms: float | None,
    traces: Mapping[str, Mapping[str, Any]],
) -> None:
    trace = traces.get(node.message_id, {})
    node.handler = trace.get("handler")
    node.duration_ms = trace.get("duration_ms")

    node_time_ms = _parse_time_ms(node.time)
    if parent_time_ms is not None and node_time_ms is not None:
        node.delta_ms = round(node_time_ms - parent_time_ms, 2)

    for child in node.children:
        _decorate_node(child, node_time_ms, traces)


def _load_traces_for_correlation(
    domains: list[Domain], correlation_id: str
) -> dict[str, dict[str, Any]]:
    """Return the handler and duration of the latest handler trace per message ID in a chain.

    The function reads the last 24 hours of the Redis trace stream. The result
    is empty when no domain has Redis or the read fails.
    """
    traces: dict[str, dict[str, Any]] = {}

    redis_conn: Any = None
    for d in domains:
        try:
            with d.domain_context():
                broker = d.brokers.get("default")
                redis_conn = redis_client(broker)
                if redis_conn is not None:
                    break
        except Exception:  # One broken domain must not stop the search for Redis.
            logger.debug(
                "Could not get the Redis broker of domain %s", d.name, exc_info=True
            )
            continue
    else:
        return traces

    # A read of the whole trace stream would use unbounded memory.
    now_ms = int(_time.time() * 1000)
    min_id = str(now_ms - 86_400_000)

    try:
        raw_entries = redis_conn.xrange(TRACE_STREAM, min=min_id)
    except Exception:  # The events still show without trace data.
        logger.debug("Failed to read trace stream for enrichment", exc_info=True)
        return traces

    return _handler_traces_by_message(raw_entries, correlation_id)


def _handler_traces_by_message(
    raw_entries: list[tuple[Any, dict[Any, Any]]], correlation_id: str
) -> dict[str, dict[str, Any]]:
    """Map message IDs to the handler and duration of their latest trace.

    Keeps only ``handler.completed`` and ``handler.failed`` entries for
    ``correlation_id``.
    """
    traces: dict[str, dict[str, Any]] = {}

    for _stream_id, fields in raw_entries:
        trace = decode_trace(fields)
        if trace is None:
            logger.debug("Skipping malformed trace entry during correlation enrichment")
            continue

        if trace.get("correlation_id") != correlation_id:
            continue

        event_type = trace.get("event", "")
        if event_type not in ("handler.completed", "handler.failed"):
            continue

        mid = trace.get("message_id")
        if mid and isinstance(mid, str):
            traces[mid] = {
                "handler": trace.get("handler"),
                "duration_ms": trace_number(trace.get("duration_ms")),
            }

    return traces


def _sum_tree_duration(node: CausationNode) -> float:
    total = node.duration_ms or 0.0
    for child in node.children:
        total += _sum_tree_duration(child)
    return total


def build_correlation_response(
    domains: list[Domain], correlation_id: str
) -> dict[str, Any] | None:
    """Return the correlation chain of ``correlation_id``, or ``None`` when no store has it.

    Uses the first domain's event store that holds messages with this
    correlation ID. ``events`` lists the messages in global position order.
    ``tree`` is their causation tree. When trace data is available, each tree
    node carries its handler, processing duration and latency. ``total_duration_ms``
    is then the sum of the handler durations in the tree.
    """
    for domain in _unique_store_domains(domains):
        try:
            with domain.domain_context():
                store = domain.event_store
                if store._adapter is None:
                    continue
                group = load_correlation_group(store._adapter, correlation_id)
                if not group:
                    continue

                return _correlation_response_from_group(
                    domains, correlation_id, group, domain.name
                )
        except Exception:  # The next store may hold the chain.
            logger.debug(
                "Failed to build correlation chain from %s",
                domain.name,
                exc_info=True,
            )

    return None


def _correlation_response_from_group(
    domains: list[Domain],
    correlation_id: str,
    group: Sequence[Mapping[str, Any]],
    domain_name: str,
) -> dict[str, Any]:
    events = [_serialize_message(msg, domain_name) for msg in group]
    events.sort(key=lambda e: e.get("global_position") or 0)

    traces = _load_traces_for_correlation(domains, correlation_id)

    tree_root = build_tree_from_group(group)
    if tree_root is not None:
        _decorate_tree(tree_root, traces)
    tree = asdict(tree_root) if tree_root else None

    total_duration_ms: float | None = None
    if tree_root:
        total = _sum_tree_duration(tree_root)
        total_duration_ms = round(total, 2) if total > 0 else None

    return {
        "correlation_id": correlation_id,
        "events": events,
        "tree": tree,
        "total_duration_ms": total_duration_ms,
        "event_count": len(events),
    }


def collect_aggregate_history(
    domains: list[Domain],
    stream_category: str,
    aggregate_id: str,
) -> dict[str, Any] | None:
    """Return all events of one aggregate instance, or ``None`` if no store has it.

    The events keep the position order in which the event store returns the
    stream. ``current_version`` is the position of the last message in the stream.
    """
    stream_name = f"{stream_category}-{aggregate_id}"

    for domain in _unique_store_domains(domains):
        try:
            with domain.domain_context():
                store = domain.event_store
                if store._adapter is None:
                    continue
                raw_messages = store._get_stream_messages(stream_name, limit=1_000_000)
                if not raw_messages:
                    continue

                events = [_serialize_message(msg, domain.name) for msg in raw_messages]

                last_msg = raw_messages[-1]
                current_version = last_msg.get("position")

                return {
                    "stream": stream_name,
                    "aggregate_id": aggregate_id,
                    "stream_category": stream_category,
                    "current_version": current_version,
                    "events": events,
                    "event_count": len(events),
                }
        except Exception:  # The next store may hold the stream.
            logger.debug(
                "Failed to read aggregate history from %s",
                domain.name,
                exc_info=True,
            )

    return None


def _extract_correlation_id(msg: Mapping[str, Any]) -> str | None:
    metadata = msg.get("metadata")
    if not metadata or not isinstance(metadata, dict):
        return None
    domain_meta = metadata.get("domain")
    if not domain_meta or not isinstance(domain_meta, dict):
        return None
    correlation_id: str | None = domain_meta.get("correlation_id")
    return correlation_id


def _group_by_correlation(
    domains: list[Domain],
) -> dict[str, list[tuple[Mapping[str, Any], str]]]:
    """Return the messages of the distinct event stores grouped by correlation ID.

    Each group is in global position order. Snapshot messages and messages
    without a correlation ID are left out.
    """
    groups: dict[str, list[tuple[Mapping[str, Any], str]]] = defaultdict(list)

    for domain in _unique_store_domains(domains):
        try:
            with domain.domain_context():
                store = domain.event_store
                if store._adapter is None:
                    continue
                raw_messages = store._get_all_messages(limit=1_000_000)

                for cid, msg, msg_domain in _correlated_messages(
                    raw_messages, domain.name
                ):
                    groups[cid].append((msg, msg_domain))
        except Exception:  # One unreadable store must not break the grouping.
            logger.debug(
                "Failed to read events from %s for grouping",
                domain.name,
                exc_info=True,
            )

    for group in groups.values():
        group.sort(key=lambda x: x[0].get("global_position", 0))

    return groups


def _correlated_messages(
    raw_messages: Sequence[Mapping[str, Any]], domain_name: str
) -> Iterator[tuple[str, Mapping[str, Any], str]]:
    """Yield ``(correlation_id, raw_msg, domain_name)`` for each correlated message.

    Skips snapshot messages and messages without a correlation ID.
    """
    for msg in raw_messages:
        stream = msg.get("stream_name", "")
        if _is_snapshot(stream, msg):
            continue
        cid = _extract_correlation_id(msg)
        if cid:
            yield cid, msg, _domain_from_stream(stream) or domain_name


def _build_trace_summary(
    correlation_id: str,
    group: list[tuple[Mapping[str, Any], str]],
) -> dict[str, Any]:
    """Return the summary of a correlation group whose first message is the root.

    The caller sorts by the ``_root_global_position`` key and then removes it.
    """
    root_msg = group[0][0]
    metadata = root_msg.get("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    headers = metadata.get("headers", {})
    if not isinstance(headers, dict):
        headers = {}
    root_type = root_msg.get("type", headers.get("type", "?"))

    time_val = root_msg.get("time")
    started_at: str | None
    if time_val and hasattr(time_val, "isoformat"):
        started_at = time_val.isoformat()
    elif time_val:
        started_at = str(time_val)
    else:
        started_at = headers.get("time")

    streams: list[str] = []
    seen_streams: set[str] = set()
    for msg, _ in group:
        stream = msg.get("stream_name", "")
        if stream and stream not in seen_streams:
            seen_streams.add(stream)
            streams.append(stream)

    return {
        "correlation_id": correlation_id,
        "root_type": root_type,
        "event_count": len(group),
        "started_at": started_at,
        "streams": streams,
        "_root_global_position": root_msg.get("global_position", 0),
    }


def collect_recent_traces(
    domains: list[Domain],
    *,
    limit: int = _DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Return the most recent correlation chains as trace summaries.

    Chains are sorted by the timestamp of their first (root) message,
    most recent first.
    """
    groups = _group_by_correlation(domains)

    summaries = [_build_trace_summary(cid, grp) for cid, grp in groups.items() if grp]

    summaries.sort(key=lambda s: s.get("_root_global_position", 0), reverse=True)

    result = summaries[:limit]
    for s in result:
        s.pop("_root_global_position", None)
    return result


def search_traces(
    domains: list[Domain],
    *,
    aggregate_id: str | None = None,
    event_type: str | None = None,
    command_type: str | None = None,
    stream_category: str | None = None,
    limit: int = _DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Return the summaries of the matching correlation chains, newest root first.

    A chain matches when any one of its messages matches any one of the
    given filters.

    Args:
        domains: Domains whose distinct event stores the function searches.
        aggregate_id: Match chains containing a message for this aggregate ID.
        event_type: Match chains containing a message of this type.
        command_type: Match chains containing a command of this type.
        stream_category: Match chains containing a message in this stream
            category.
        limit: Maximum number of results to return.
    """
    if not any((aggregate_id, event_type, command_type, stream_category)):
        raise ValueError(
            "At least one search parameter must be provided: "
            "aggregate_id, event_type, command_type, or stream_category"
        )

    groups = _group_by_correlation(domains)

    matching: list[dict[str, Any]] = []

    for cid, grp in groups.items():
        if not grp:
            continue

        if _chain_matches(grp, aggregate_id, event_type, command_type, stream_category):
            matching.append(_build_trace_summary(cid, grp))

    matching.sort(key=lambda s: s.get("_root_global_position", 0), reverse=True)
    result = matching[:limit]
    for s in result:
        s.pop("_root_global_position", None)
    return result


def _chain_matches(
    grp: list[tuple[Mapping[str, Any], str]],
    aggregate_id: str | None,
    event_type: str | None,
    command_type: str | None,
    stream_category: str | None,
) -> bool:
    """Return True when any message in the chain matches any filter that is set."""
    for msg, _ in grp:
        if aggregate_id and _extract_aggregate_id(msg) == aggregate_id:
            return True
        if event_type and _extract_event_type(msg) == event_type:
            return True
        if (
            command_type
            and _extract_event_type(msg) == command_type
            and _extract_kind(msg) == "COMMAND"
        ):
            return True
        if stream_category and _extract_stream_category(msg) == stream_category:
            return True
    return False


def create_timeline_router(domains: list[Domain]) -> APIRouter:
    """Return the router for the timeline API."""
    router = APIRouter()

    @router.get("/timeline/events")
    async def list_events(
        cursor: int = Query(0, ge=0, description="Global position cursor"),
        limit: int = Query(
            _DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT, description="Page size"
        ),
        order: str = Query("asc", pattern="^(asc|desc)$", description="Sort order"),
        stream_category: str | None = Query(
            None, description="Filter by stream category"
        ),
        event_type: str | None = Query(None, description="Filter by event type"),
        aggregate_id: str | None = Query(None, description="Filter by aggregate ID"),
        kind: str | None = Query(
            None, pattern="^(EVENT|COMMAND)$", description="Filter by kind"
        ),
    ) -> JSONResponse:
        """Return one page of the ``$all`` stream messages that pass the filters."""
        events, next_cursor = collect_all_events(
            domains,
            cursor=cursor,
            limit=limit,
            order=order,
            stream_category=stream_category,
            event_type=event_type,
            aggregate_id=aggregate_id,
            kind=kind,
        )

        return JSONResponse(
            content={
                "events": events,
                "next_cursor": next_cursor,
                "count": len(events),
            }
        )

    @router.get("/timeline/events/{message_id}")
    async def get_event(message_id: str) -> JSONResponse:
        """Return one message with its full payload and metadata."""
        event = find_event_by_id(domains, message_id)
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")
        return JSONResponse(content=event)

    @router.get("/timeline/stats")
    async def get_stats() -> JSONResponse:
        """Return summary statistics for the event store timeline."""
        stats = collect_timeline_stats(domains)
        return JSONResponse(content=stats)

    @router.get("/timeline/correlation/{correlation_id}")
    async def get_correlation_chain(correlation_id: str) -> JSONResponse:
        """Return every message in a correlation chain, with its causation tree."""
        result = build_correlation_response(domains, correlation_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail="No events found for correlation ID",
            )
        return JSONResponse(content=result)

    @router.get("/timeline/aggregate/{stream_category}/{aggregate_id}")
    async def get_aggregate_history(
        stream_category: str, aggregate_id: str
    ) -> JSONResponse:
        """Return the full event history of one aggregate instance."""
        result = collect_aggregate_history(domains, stream_category, aggregate_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail="No events found for aggregate",
            )
        return JSONResponse(content=result)

    @router.get("/timeline/traces/recent")
    async def list_recent_traces(
        limit: int = Query(
            _DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT, description="Max traces to return"
        ),
    ) -> JSONResponse:
        """Return the most recent correlation chains as summaries."""
        traces = collect_recent_traces(domains, limit=limit)
        return JSONResponse(content={"traces": traces, "count": len(traces)})

    @router.get("/timeline/traces/search")
    async def search_traces_endpoint(
        aggregate_id: str | None = Query(None, description="Filter by aggregate ID"),
        event_type: str | None = Query(None, description="Filter by event type"),
        command_type: str | None = Query(None, description="Filter by command type"),
        stream_category: str | None = Query(
            None, description="Filter by stream category"
        ),
        limit: int = Query(
            _DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT, description="Max traces to return"
        ),
    ) -> JSONResponse:
        """Return the correlation chains that match an aggregate ID, event type, command type or stream category."""
        if not any([aggregate_id, event_type, command_type, stream_category]):
            raise HTTPException(
                status_code=400,
                detail="At least one search parameter is required",
            )

        traces = search_traces(
            domains,
            aggregate_id=aggregate_id,
            event_type=event_type,
            command_type=command_type,
            stream_category=stream_category,
            limit=limit,
        )
        return JSONResponse(content={"traces": traces, "count": len(traces)})

    return router
