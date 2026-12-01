"""Report how far each projection trails the events its projectors read."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.profiles import SubscriptionType

# This module reuses private helpers from ``subscription_status``. Each helper
# reads one subscription's position and fills ``lag`` and ``last_updated``.
from protean.server.subscription_status import (
    SubscriptionStatus,
    _classify_status,
    _collect_event_store_status,
    _collect_stream_status,
    _parse_time,
)

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


@dataclass
class ProjectionStatus:
    """Staleness, event lag and row count of one projection at one moment."""

    projection_name: str
    """Class name of the projection, such as ``"OrderSummary"``."""

    projectors: list[str]
    """Names of the projectors that write to the projection."""

    last_updated: str | None
    """ISO timestamp of the latest position update across the projectors, or ``None``."""

    staleness_seconds: float | None
    """Seconds behind, for the projector furthest behind.

    The value is ``0`` when caught up and the seconds since the last update when
    lagging. It is ``None`` when unknown or never updated.
    """

    lag: int | None
    """Events behind the stream head, for the projector furthest behind, or ``None``."""

    row_count: int | None
    """Rows in the projection's store, or ``None`` when the store cannot count them."""

    status: str
    """One of ``"ok"``, ``"lagging"`` or ``"unknown"``."""

    def to_dict(self) -> dict[str, Any]:
        """Return the snapshot as a plain dict."""
        return asdict(self)


def collect_projection_statuses(
    domain: Domain, *, include_row_count: bool = True
) -> list[ProjectionStatus]:
    """Return a staleness snapshot of every projection in the domain.

    Reads the position of each projector subscription and groups the results by
    the projection the projector writes to. The engine does not need to run.

    Args:
        domain: An initialised domain.
        include_row_count: Run a row ``COUNT`` query per projection. The metrics
            scrape passes ``False`` because it reads only staleness. The CLI
            keeps ``True`` to show row counts.

    Returns:
        One :class:`ProjectionStatus` per registered projection.
    """
    statuses: list[ProjectionStatus] = []
    config_resolver = ConfigResolver(domain)
    now = domain.clock.now()

    for record in domain.registry.projections.values():
        projection_cls = record.cls
        feeders = _feeder_statuses(domain, projection_cls, config_resolver)
        projectors = sorted({f.handler_name for f in feeders})
        row_count = _row_count(domain, projection_cls) if include_row_count else None
        statuses.append(_aggregate(projection_cls, feeders, projectors, now, row_count))

    return statuses


def _feeder_statuses(
    domain: Domain,
    projection_cls: type,
    config_resolver: ConfigResolver,
) -> list[SubscriptionStatus]:
    """Return the status of each projector subscription that feeds the projection.

    A projector has one subscription per stream category.
    """
    feeders: list[SubscriptionStatus] = []

    for projector_name, record in domain.registry.projectors.items():
        projector_cls = record.cls
        if projector_cls.meta_.projector_for is not projection_cls:
            continue

        for stream_category in projector_cls.meta_.stream_categories:
            sub_name = f"{projector_name}-{stream_category}"
            config = config_resolver.resolve(
                projector_cls, stream_category=stream_category
            )
            if config.subscription_type == SubscriptionType.EVENT_STORE:
                feeders.append(
                    _collect_event_store_status(
                        domain, sub_name, projector_cls, stream_category
                    )
                )
            else:
                feeders.append(
                    _collect_stream_status(
                        domain, sub_name, projector_cls, stream_category
                    )
                )

    return feeders


def _aggregate(
    projection_cls: type,
    feeders: list[SubscriptionStatus],
    projectors: list[str],
    now: datetime,
    row_count: int | None,
) -> ProjectionStatus:
    """Combine the projector statuses into one snapshot of the projection."""
    lags = [f.lag for f in feeders if f.lag is not None]
    lag = max(lags) if lags else None

    parsed = [(f, _parse_time(f.last_updated)) for f in feeders]
    times = [t for _, t in parsed if t is not None]
    last_updated = max(times) if times else None

    stale_values: list[float] = []
    for feeder, feeder_time in parsed:
        if feeder.lag is None:
            continue
        if feeder.lag == 0:
            stale_values.append(0.0)
            continue
        if feeder_time is not None:
            # Clock skew can put a position timestamp ahead of ``now``.
            stale_values.append(max(0.0, (now - feeder_time).total_seconds()))
    staleness_seconds = max(stale_values) if stale_values else None

    status = _classify_status(lag)

    return ProjectionStatus(
        projection_name=projection_cls.__name__,
        projectors=projectors,
        last_updated=last_updated.isoformat() if last_updated else None,
        staleness_seconds=staleness_seconds,
        lag=lag,
        row_count=row_count,
        status=status,
    )


def _row_count(domain: Domain, projection_cls: type) -> int | None:
    """Return the row count of the projection's store, or ``None`` when it fails.

    A store that cannot count, such as a cache, gives ``None``.
    """
    try:
        with domain.domain_context():
            return domain.repository_for(projection_cls).query.count()
    except Exception as exc:  # noqa: BLE001 - status probe: any store fault means "uncountable"
        logger.debug(
            "Could not count rows for projection %s: %s",
            projection_cls.__name__,
            exc,
        )
        return None
