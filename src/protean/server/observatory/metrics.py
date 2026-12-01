"""Prometheus metrics endpoint of the Observatory.

OTel instrument names use dot notation, such as ``protean.db.pool_size``. The
Prometheus export turns the dots into underscores, as in ``protean_db_pool_size``.
The hand-rolled fallback writes the underscore form directly.

The "Metrics catalog" section of ``docs/guides/server/opentelemetry.md`` lists the
OTel counters and histograms.
"""

import logging
import time
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, TypeVar, cast

from fastapi import Response

from protean.domain import Domain
from protean.port.health import PoolStats
from protean.server._redis import redis_client
from protean.utils.telemetry import (
    _TELEMETRY_INIT_KEY,
    create_observation,
    get_meter,
    get_meter_provider,
    get_prometheus_text,
)

if TYPE_CHECKING:
    from protean.infra.broker import Broker
    from protean.server.projection_status import ProjectionStatus
    from protean.server.subscription_status import SubscriptionStatus

logger = logging.getLogger(__name__)

_PoolStatKey = Literal["size", "checked_out", "overflow", "checked_in"]

_T = TypeVar("_T")


class _ScrapeCache:
    """Cache collection results for a short time so one scrape collects once.

    OTel calls the observable gauge callbacks one after another during a
    Prometheus scrape. Without the cache, each subscription gauge callback
    would call ``collect_subscription_statuses()`` for every domain again.
    """

    def __init__(self, ttl_seconds: float = 2.0) -> None:
        self._ttl = ttl_seconds
        self._data: dict[str, tuple[float, Any]] = {}

    def get(self, key: str, collector: Callable[[], _T]) -> _T:
        now = time.monotonic()
        entry = self._data.get(key)
        if entry is not None:
            ts, value = entry
            if now - ts < self._ttl:
                return cast("_T", value)
        value = collector()
        self._data[key] = (now, value)
        return value

    def clear(self) -> None:
        self._data.clear()


_scrape_cache = _ScrapeCache()


def _collect_subscription_statuses(
    domains: list[Domain],
) -> list[tuple[Domain, "SubscriptionStatus"]]:
    """Return a ``(domain, status)`` pair for every subscription, cached for one scrape."""

    def _do_collect() -> list[tuple[Domain, "SubscriptionStatus"]]:
        from protean.server.subscription_status import (  # noqa: PLC0415
            collect_subscription_statuses,
        )

        results: list[tuple[Domain, SubscriptionStatus]] = []
        for domain in domains:
            try:
                statuses = collect_subscription_statuses(domain)
                results.extend((domain, s) for s in statuses)
            except Exception as exc:  # noqa: BLE001 - one domain's failure must not stop the scrape
                logger.debug(
                    "Shared collection: subscription status failed for %s: %s",
                    domain.name,
                    exc,
                )
        return results

    return _scrape_cache.get("subscription_statuses", _do_collect)


def _collect_projection_statuses(
    domains: list[Domain],
) -> list[tuple[Domain, "ProjectionStatus"]]:
    """Return a ``(domain, status)`` pair for every projection, cached for one scrape."""

    def _do_collect() -> list[tuple[Domain, "ProjectionStatus"]]:
        from protean.server.projection_status import (  # noqa: PLC0415
            collect_projection_statuses,
        )

        results: list[tuple[Domain, ProjectionStatus]] = []
        for domain in domains:
            try:
                # The scrape reads only staleness, so it skips the row COUNT
                # queries.
                results.extend(
                    (domain, s)
                    for s in collect_projection_statuses(
                        domain, include_row_count=False
                    )
                )
            except Exception as exc:  # noqa: BLE001 - one domain's failure must not stop the scrape
                logger.debug(
                    "Shared collection: projection status failed for %s: %s",
                    domain.name,
                    exc,
                )
        return results

    return _scrape_cache.get("projection_statuses", _do_collect)


def _collect_pool_stats(
    domains: list[Domain],
) -> list[tuple[str, str, PoolStats]]:
    """Return ``(provider_name, database_type, pool)`` for each provider with a pool, cached for one scrape."""

    def _do_collect() -> list[tuple[str, str, PoolStats]]:
        results: list[tuple[str, str, PoolStats]] = []
        for domain in domains:
            try:
                _append_provider_pool_stats(results, domain)
            except Exception as exc:  # noqa: BLE001 - one domain's failure must not stop the scrape
                logger.debug(
                    "Shared collection: pool stats failed for %s: %s",
                    domain.name,
                    exc,
                )
        return results

    return _scrape_cache.get("pool_stats", _do_collect)


def _append_provider_pool_stats(
    results: list[tuple[str, str, PoolStats]], domain: Domain
) -> None:
    """Append a row to *results* for each provider of *domain* that reports a non-empty pool.

    A provider that raises leaves the rows of the providers before it in place.
    """
    with domain.domain_context():
        providers = domain.databases
        if providers and providers._databases:
            for name, provider in providers._databases.items():
                pool = provider.health().pool
                if pool:
                    db_type = getattr(provider, "database_type", "unknown")
                    results.append((name, db_type, pool))


def _collect_broker_pool_stats(
    domains: list[Domain],
) -> list[tuple[str, int, int, int]]:
    """Return ``(broker_name, active, available, max_conn)`` for each broker with a Redis pool, cached for one scrape."""

    def _do_collect() -> list[tuple[str, int, int, int]]:
        results: list[tuple[str, int, int, int]] = []
        for domain in domains:
            try:
                _append_broker_pool_stats(results, domain)
            except Exception as exc:  # noqa: BLE001 - one domain's failure must not stop the scrape
                logger.debug(
                    "Shared collection: broker pool stats failed for %s: %s",
                    domain.name,
                    exc,
                )
        return results

    return _scrape_cache.get("broker_pool_stats", _do_collect)


def _append_broker_pool_stats(
    results: list[tuple[str, int, int, int]], domain: Domain
) -> None:
    """Append a row to *results* for each broker of *domain* that has a Redis connection pool.

    A broker that raises leaves the rows of the brokers before it in place.
    """
    with domain.domain_context():
        brokers = domain.brokers
        if brokers and brokers._brokers:
            for name, broker in brokers._brokers.items():
                row = _broker_pool_row(name, broker)
                if row is not None:
                    results.append(row)


def _broker_pool_row(name: str, broker: "Broker") -> tuple[str, int, int, int] | None:
    """Return ``(name, active, available, max_conn)`` for *broker*'s Redis pool.

    Returns ``None`` when the broker has no Redis instance or no pool.
    """
    redis_inst = redis_client(broker)
    if redis_inst is None:
        return None
    pool = getattr(redis_inst, "connection_pool", None)
    if pool is None:
        return None
    created = getattr(pool, "_created_connections", 0)
    available = len(getattr(pool, "_available_connections", []))
    max_conn = getattr(pool, "max_connections", 0)
    active = created - available
    return (name, active, available, max_conn)


_GAUGES_REGISTERED_KEY = "_otel_infra_gauges_registered"


def _register_infrastructure_gauges(domains: list[Domain]) -> None:
    """Register the infrastructure ``ObservableGauge`` callbacks once, on the first domain with an active meter.

    Only the fallback text from ``_hand_rolled_metrics`` reports the stream and
    per-consumer gauges.
    """
    if not domains:
        return

    target_domain = _first_domain_with_meter(domains)
    if target_domain is None:
        return

    if getattr(target_domain, _GAUGES_REGISTERED_KEY, False):
        return

    meter = get_meter(target_domain, name="protean.infrastructure")

    _register_outbox_gauge(meter, domains)
    _register_broker_gauges(meter, target_domain)
    _register_subscription_gauges(meter, domains)
    _register_pool_gauges(meter, domains)
    _register_broker_pool_gauge(meter, domains)
    _register_projection_gauge(meter, domains)

    setattr(target_domain, _GAUGES_REGISTERED_KEY, True)


def _first_domain_with_meter(domains: list[Domain]) -> Domain | None:
    """Return the first domain that went through ``init_telemetry()`` and has a meter provider."""
    # Checking the init flag keeps a MagicMock test double from matching.
    for d in domains:
        if (
            getattr(d, _TELEMETRY_INIT_KEY, False) is True
            and get_meter_provider(d) is not None
        ):
            return d
    return None


def _register_outbox_gauge(meter: Any, domains: list[Domain]) -> None:
    meter.create_observable_gauge(
        "protean.outbox.pending_count",
        callbacks=[partial(_outbox_observations, domains)],
        description="Current pending outbox messages",
    )


def _outbox_observations(domains: list[Domain], _options: Any) -> list[Any]:
    observations: list[Any] = []
    for domain in domains:
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")
                counts = outbox_repo.count_by_status()
                pending_total = counts.get("pending", 0)
                observations.append(
                    create_observation(
                        pending_total,
                        {"domain": domain.name},
                    )
                )
        except Exception as exc:  # noqa: BLE001 - a gauge callback must not raise into the SDK
            logger.debug(
                "Gauge callback: outbox query failed for %s: %s", domain.name, exc
            )
    return observations


def _register_broker_gauges(meter: Any, target_domain: Domain) -> None:
    meter.create_observable_gauge(
        "protean_broker_up",
        callbacks=[
            partial(_broker_observations, target_domain, "broker_up", _broker_up)
        ],
        description="Broker health (1=up, 0=down)",
    )
    meter.create_observable_gauge(
        "protean_broker_memory_bytes",
        callbacks=[
            partial(
                _broker_observations,
                target_domain,
                "broker_memory",
                _broker_used_memory,
            )
        ],
        description="Broker memory usage in bytes",
        unit="By",
    )
    meter.create_observable_gauge(
        "protean_broker_connected_clients",
        callbacks=[
            partial(
                _broker_observations,
                target_domain,
                "broker_clients",
                _broker_connected_clients,
            )
        ],
        description="Number of connected broker clients",
    )
    meter.create_observable_gauge(
        "protean_broker_ops_per_sec",
        callbacks=[
            partial(
                _broker_observations, target_domain, "broker_ops", _broker_ops_per_sec
            )
        ],
        description="Broker operations per second",
        unit="{operation}/s",
    )


def _broker_observations(
    target_domain: Domain,
    query: str,
    read_value: Callable[[dict[str, Any]], Any],
    _options: Any,
) -> list[Any]:
    """Observe *read_value* of the default broker's health, or 0 when the broker is missing or raises."""
    try:
        with target_domain.domain_context():
            broker = target_domain.brokers.get("default")
            if broker:
                return [create_observation(read_value(broker.health()))]
    except Exception as exc:  # noqa: BLE001 - a gauge callback must not raise into the SDK
        logger.debug("Gauge callback: %s query failed: %s", query, exc)
    return [create_observation(0)]


def _broker_up(health: dict[str, Any]) -> int:
    details = health.get("details", {})
    return 1 if health.get("connected") and details.get("healthy") else 0


def _broker_used_memory(health: dict[str, Any]) -> Any:
    return health.get("details", {}).get("used_memory", 0)


def _broker_connected_clients(health: dict[str, Any]) -> Any:
    return health.get("details", {}).get("connected_clients", 0)


def _broker_ops_per_sec(health: dict[str, Any]) -> Any:
    return health.get("details", {}).get("instantaneous_ops_per_sec", 0)


def _register_subscription_gauges(meter: Any, domains: list[Domain]) -> None:
    for metric_name, field, description, transform in [
        (
            "protean.subscription.consumer_lag",
            "lag",
            "Messages behind stream head",
            None,
        ),
        (
            "protean.subscription.pending_messages",
            "pending",
            "Unacknowledged messages",
            None,
        ),
        (
            "protean_subscription_dlq_depth",
            "dlq_depth",
            "Dead letter queue depth",
            None,
        ),
        (
            "protean_subscription_status",
            "status",
            "Subscription health (1=ok, 0=not ok)",
            _status_flag,
        ),
    ]:
        meter.create_observable_gauge(
            metric_name,
            callbacks=[partial(_subscription_observations, domains, field, transform)],
            description=description,
        )

    # The loop above sets no unit, and this gauge carries `s`. The shared
    # callback skips None, so an unknown lag in seconds is not reported.
    meter.create_observable_gauge(
        "protean.subscription.lag_seconds",
        callbacks=[partial(_subscription_observations, domains, "lag_seconds", None)],
        description="Seconds since a subscription's last processed position",
        unit="s",
    )


def _status_flag(status: Any) -> int:
    return 1 if status == "ok" else 0


def _subscription_observations(
    domains: list[Domain],
    field: str,
    transform: Callable[[Any], Any] | None,
    _options: Any,
) -> list[Any]:
    observations: list[Any] = []
    for domain, s in _collect_subscription_statuses(domains):
        attrs = {
            "domain": domain.name,
            "handler": s.handler_name,
            "stream": s.stream_category,
            "type": s.subscription_type,
        }
        value = getattr(s, field)
        if transform is not None:
            value = transform(value)
        if value is not None:
            observations.append(create_observation(value, attrs))
    return observations


def _register_pool_gauges(meter: Any, domains: list[Domain]) -> None:
    pool_gauges: list[tuple[_PoolStatKey, str, str]] = [
        ("size", "protean.db.pool_size", "Database connection pool size"),
        (
            "checked_out",
            "protean.db.pool_checked_out",
            "Checked out database connections",
        ),
        ("overflow", "protean.db.pool_overflow", "Overflow database connections"),
        ("checked_in", "protean.db.pool_checked_in", "Available database connections"),
    ]
    for stat_key, metric_name, description in pool_gauges:
        meter.create_observable_gauge(
            metric_name,
            callbacks=[partial(_pool_observations, domains, stat_key)],
            description=description,
            unit="{connection}",
        )


def _pool_observations(
    domains: list[Domain], stat_key: _PoolStatKey, _options: Any
) -> list[Any]:
    observations: list[Any] = []
    for name, db_type, stats in _collect_pool_stats(domains):
        attrs = {"provider_name": name, "database_type": db_type}
        observations.append(create_observation(stats.get(stat_key, 0), attrs))
    return observations


def _register_broker_pool_gauge(meter: Any, domains: list[Domain]) -> None:
    meter.create_observable_gauge(
        "protean.broker.pool_active_connections",
        callbacks=[partial(_broker_pool_active_observations, domains)],
        description="Active broker pool connections",
        unit="{connection}",
    )


def _broker_pool_active_observations(domains: list[Domain], _options: Any) -> list[Any]:
    observations: list[Any] = []
    for name, active, _available, _max_conn in _collect_broker_pool_stats(domains):
        observations.append(create_observation(active, {"broker_name": name}))
    return observations


def _register_projection_gauge(meter: Any, domains: list[Domain]) -> None:
    meter.create_observable_gauge(
        "protean.projection.staleness_seconds",
        callbacks=[partial(_projection_staleness_observations, domains)],
        description="Seconds a projection is behind its source events",
        unit="s",
    )


def _projection_staleness_observations(
    domains: list[Domain], _options: Any
) -> list[Any]:
    observations: list[Any] = []
    for domain, p in _collect_projection_statuses(domains):
        if p.staleness_seconds is None:
            continue
        observations.append(
            create_observation(
                p.staleness_seconds,
                {"domain": domain.name, "projection": p.projection_name},
            )
        )
    return observations


def _hand_rolled_metrics(domains: list[Domain]) -> str:
    """Return the fallback Prometheus text, which the endpoint serves when no domain returns OTel text."""
    lines: list[str] = []

    _append_outbox_lines(lines, domains)
    _append_broker_lines(lines, domains)
    _append_subscription_lines(lines, domains)
    _append_projection_lines(lines, domains)
    _append_consumer_lines(lines, domains)
    _append_pool_lines(lines, domains)
    _append_broker_pool_lines(lines, domains)

    lines.append("")  # The text ends with a newline.
    return "\n".join(lines)


# Each section helper below appends to ``lines`` as it goes, so a section that
# fails part-way keeps the lines it wrote before the failure.


def _append_gauge_header(lines: list[str], name: str, help_text: str) -> None:
    """Append a blank line and the ``HELP`` and ``TYPE gauge`` lines for *name*."""
    lines.append("")
    lines.append(f"# HELP {name} {help_text}")
    lines.append(f"# TYPE {name} gauge")


def _append_outbox_lines(lines: list[str], domains: list[Domain]) -> None:
    lines.append("# HELP protean_outbox_pending_count Current pending outbox messages")
    lines.append("# TYPE protean_outbox_pending_count gauge")

    for domain in domains:
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")
                counts = outbox_repo.count_by_status()
                pending_total = counts.get("pending", 0)
                lines.append(
                    f'protean_outbox_pending_count{{domain="{domain.name}"}} {pending_total}'
                )
        except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
            logger.debug(f"Metrics: outbox query failed for {domain.name}: {e}")


def _append_broker_lines(lines: list[str], domains: list[Domain]) -> None:
    """Append the broker and stream gauges read from the first domain's broker."""
    try:
        first_domain = domains[0]
        with first_domain.domain_context():
            broker = first_domain.brokers.get("default")
            if broker:
                _append_broker_health_lines(lines, broker.health())
    except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
        logger.debug(f"Metrics: broker query failed: {e}")


def _append_broker_health_lines(lines: list[str], health: dict[str, Any]) -> None:
    details = health.get("details", {})
    is_connected = health.get("connected", False)

    _append_gauge_header(lines, "protean_broker_up", "Broker health (1=up, 0=down)")
    lines.append(
        f"protean_broker_up {1 if is_connected and details.get('healthy') else 0}"
    )

    _append_gauge_header(
        lines, "protean_broker_memory_bytes", "Broker memory usage in bytes"
    )
    lines.append(f"protean_broker_memory_bytes {details.get('used_memory', 0)}")

    _append_gauge_header(
        lines,
        "protean_broker_connected_clients",
        "Number of connected broker clients",
    )
    lines.append(
        f"protean_broker_connected_clients {details.get('connected_clients', 0)}"
    )

    _append_gauge_header(
        lines, "protean_broker_ops_per_sec", "Broker operations per second"
    )
    lines.append(
        f"protean_broker_ops_per_sec {details.get('instantaneous_ops_per_sec', 0)}"
    )

    message_counts = details.get("message_counts", {})
    _append_gauge_header(
        lines, "protean_stream_messages_total", "Total messages in streams"
    )
    lines.append(
        f"protean_stream_messages_total {message_counts.get('total_messages', 0)}"
    )

    _append_gauge_header(
        lines, "protean_stream_pending", "Pending (in-flight) messages"
    )
    lines.append(f"protean_stream_pending {message_counts.get('in_flight', 0)}")

    streams_info = details.get("streams", {})
    _append_gauge_header(lines, "protean_streams_count", "Number of active streams")
    lines.append(f"protean_streams_count {streams_info.get('count', 0)}")

    cg_info = details.get("consumer_groups", {})
    _append_gauge_header(
        lines, "protean_consumer_groups_count", "Number of consumer groups"
    )
    lines.append(f"protean_consumer_groups_count {cg_info.get('count', 0)}")


def _append_subscription_lines(lines: list[str], domains: list[Domain]) -> None:
    try:
        collected = _collect_subscription_statuses(domains)
        if collected:
            _append_gauge_header(
                lines,
                "protean_subscription_consumer_lag",
                "Messages behind stream head",
            )
            _append_gauge_header(
                lines,
                "protean_subscription_pending_messages",
                "Unacknowledged messages",
            )
            _append_gauge_header(
                lines, "protean_subscription_dlq_depth", "Dead letter queue depth"
            )
            _append_gauge_header(
                lines,
                "protean_subscription_status",
                "Subscription health (1=ok, 0=not ok)",
            )
            _append_gauge_header(
                lines,
                "protean_subscription_lag_seconds",
                "Seconds since a subscription's last processed position",
            )

            for domain, s in collected:
                _append_subscription_rows(lines, domain, s)
    except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
        logger.debug(f"Metrics: subscription status failed: {e}")


def _append_subscription_rows(
    lines: list[str], domain: Domain, s: "SubscriptionStatus"
) -> None:
    labels = (
        f'domain="{domain.name}",'
        f'handler="{s.handler_name}",'
        f'stream="{s.stream_category}",'
        f'type="{s.subscription_type}"'
    )
    if s.lag is not None:
        lines.append(f"protean_subscription_consumer_lag{{{labels}}} {s.lag}")
    if s.lag_seconds is not None:
        lines.append(f"protean_subscription_lag_seconds{{{labels}}} {s.lag_seconds}")
    lines.append(f"protean_subscription_pending_messages{{{labels}}} {s.pending}")
    lines.append(f"protean_subscription_dlq_depth{{{labels}}} {s.dlq_depth}")
    lines.append(
        f"protean_subscription_status{{{labels}}} {1 if s.status == 'ok' else 0}"
    )


def _append_projection_lines(lines: list[str], domains: list[Domain]) -> None:
    try:
        projections = _collect_projection_statuses(domains)
        if projections:
            _append_gauge_header(
                lines,
                "protean_projection_staleness_seconds",
                "Seconds a projection is behind its source events",
            )
            for domain, p in projections:
                if p.staleness_seconds is None:
                    continue
                labels = f'domain="{domain.name}",projection="{p.projection_name}"'
                lines.append(
                    f"protean_projection_staleness_seconds{{{labels}}} "
                    f"{p.staleness_seconds}"
                )
    except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
        logger.debug(f"Metrics: projection staleness failed: {e}")


def _append_consumer_lines(lines: list[str], domains: list[Domain]) -> None:
    """Append the per-consumer gauges read with ``XINFO CONSUMERS``."""
    try:
        from protean.server.observatory.api import (  # noqa: PLC0415
            _discover_streams,
            _get_redis,
        )

        redis_conn = _get_redis(domains)
        if redis_conn:
            _append_gauge_header(
                lines,
                "protean_consumer_pending",
                "Per-consumer unacknowledged messages",
            )
            _append_gauge_header(
                lines,
                "protean_consumer_idle_ms",
                "Per-consumer idle time in milliseconds",
            )

            for stream_name in _discover_streams(redis_conn):
                _append_stream_consumer_lines(lines, redis_conn, stream_name)
    except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
        logger.debug(f"Metrics: consumer metrics failed: {e}")


def _append_stream_consumer_lines(
    lines: list[str], redis_conn: Any, stream_name: str
) -> None:
    from protean.server.observatory.api import _xinfo_groups  # noqa: PLC0415

    try:
        groups = _xinfo_groups(redis_conn, stream_name)
        for grp in groups:
            if not isinstance(grp, dict):
                continue
            gname = _decoded_name(grp)
            if not gname:
                continue
            _append_group_consumer_lines(lines, redis_conn, stream_name, gname)
    # One unreadable stream must not drop other metrics.
    except Exception:
        logger.debug(
            "Metrics: could not read groups of stream %s",
            stream_name,
            exc_info=True,
        )


def _append_group_consumer_lines(
    lines: list[str], redis_conn: Any, stream_name: str, gname: str
) -> None:
    from protean.server.observatory.api import _xinfo_consumers  # noqa: PLC0415

    try:
        consumers_info = _xinfo_consumers(redis_conn, stream_name, gname)
        for c in consumers_info:
            if not isinstance(c, dict):
                continue
            cname = _decoded_name(c)
            cpending = c.get("pending") or c.get(b"pending") or 0
            cidle = c.get("idle") or c.get(b"idle") or 0
            labels = f'consumer="{cname}",group="{gname}",stream="{stream_name}"'
            lines.append(f"protean_consumer_pending{{{labels}}} {int(cpending)}")
            lines.append(f"protean_consumer_idle_ms{{{labels}}} {int(cidle)}")
    # One unreadable group must not drop other metrics.
    except Exception:
        logger.debug(
            "Metrics: could not read consumers of group %s on stream %s",
            gname,
            stream_name,
            exc_info=True,
        )


def _decoded_name(info: dict[Any, Any]) -> Any:
    """Return the ``name`` entry of a Redis ``XINFO`` row, keyed by str or bytes."""
    name = info.get("name") or info.get(b"name")
    if isinstance(name, bytes):
        name = name.decode("utf-8")
    return name


def _append_pool_lines(lines: list[str], domains: list[Domain]) -> None:
    try:
        pool_data = _collect_pool_stats(domains)
        if pool_data:
            _append_gauge_header(
                lines, "protean_db_pool_size", "Database connection pool size"
            )
            _append_gauge_header(
                lines,
                "protean_db_pool_checked_out",
                "Checked out database connections",
            )
            _append_gauge_header(
                lines, "protean_db_pool_overflow", "Overflow database connections"
            )
            _append_gauge_header(
                lines, "protean_db_pool_checked_in", "Available database connections"
            )

            for name, db_type, stats in pool_data:
                labels = f'provider_name="{name}",database_type="{db_type}"'
                lines.append(f"protean_db_pool_size{{{labels}}} {stats.get('size', 0)}")
                lines.append(
                    f"protean_db_pool_checked_out{{{labels}}} {stats.get('checked_out', 0)}"
                )
                lines.append(
                    f"protean_db_pool_overflow{{{labels}}} {stats.get('overflow', 0)}"
                )
                lines.append(
                    f"protean_db_pool_checked_in{{{labels}}} {stats.get('checked_in', 0)}"
                )
    except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
        logger.debug(f"Metrics: pool stats failed: {e}")


def _append_broker_pool_lines(lines: list[str], domains: list[Domain]) -> None:
    try:
        broker_pool_data = _collect_broker_pool_stats(domains)
        if broker_pool_data:
            _append_gauge_header(
                lines,
                "protean_broker_pool_active_connections",
                "Active broker pool connections",
            )

            for name, active, _available, _max_conn in broker_pool_data:
                labels = f'broker_name="{name}"'
                lines.append(
                    f"protean_broker_pool_active_connections{{{labels}}} {active}"
                )
    except Exception as e:  # noqa: BLE001 - one section's failure must not stop the scrape
        logger.debug(f"Metrics: broker pool stats failed: {e}")


def create_metrics_endpoint(
    domains: list[Domain],
) -> Callable[[], Any]:
    """Return the Prometheus metrics endpoint function for *domains*.

    The endpoint serves the OTel Prometheus text when a domain has telemetry
    enabled. The ``opentelemetry-exporter-prometheus`` package must be
    installed as well. The OTel text carries the OTel counters and histograms
    and the infrastructure gauges.

    Otherwise the endpoint serves hand-rolled text. That text carries the same
    infrastructure gauges plus the stream and per-consumer gauges. The
    hand-rolled text carries no OTel counters or histograms. When the domain has
    no default broker, or its health check raises, the hand-rolled text leaves
    out the broker and stream gauges. In the same case, the OTel broker gauges report 0. The
    hand-rolled text reads the per-consumer gauges from the first domain with
    a Redis broker. The text leaves out the per-consumer gauges only when no
    domain has a Redis broker or Redis cannot be read.

    The endpoint registers the gauges on its first request, because the meter
    provider is set up after the domain activates.
    """
    gauges_attempted = False

    async def metrics() -> Response:
        """Return the metrics in Prometheus text exposition format."""
        nonlocal gauges_attempted

        if not gauges_attempted:
            _register_infrastructure_gauges(domains)
            gauges_attempted = True

        for domain in domains:
            otel_text = get_prometheus_text(domain)
            if otel_text is not None:
                return Response(
                    content=otel_text,
                    media_type="text/plain; version=0.0.4; charset=utf-8",
                )

        return Response(
            content=_hand_rolled_metrics(domains),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    return metrics
