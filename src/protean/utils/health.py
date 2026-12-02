"""Check whether the databases, brokers, event store and caches of a domain respond.

The Engine health server and the FastAPI health router both run these checks.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

STATUS_OK = "ok"
STATUS_DEGRADED = "degraded"
STATUS_UNAVAILABLE = "unavailable"


def check_providers(domain: Domain) -> tuple[dict[str, str], bool]:
    """Return the ping status of each database provider and whether all are ok."""
    statuses: dict[str, str] = {}
    all_ok = True
    try:
        for name, provider in domain.databases.items():
            try:
                alive = provider.ping()
                statuses[name] = STATUS_OK if alive else STATUS_UNAVAILABLE
                if not alive:
                    all_ok = False
            except Exception:  # One failing provider must not stop the other checks.
                logger.debug("Provider %s health check failed", name, exc_info=True)
                statuses[name] = STATUS_UNAVAILABLE
                all_ok = False
    except Exception:  # A health check reports a failure and never raises.
        logger.debug("Error iterating providers", exc_info=True)
        statuses["_error"] = STATUS_UNAVAILABLE
        all_ok = False
    return statuses, all_ok


def check_brokers(domain: Domain) -> tuple[dict[str, str], bool]:
    """Return the ping status of each broker and whether all are ok."""
    statuses: dict[str, str] = {}
    all_ok = True
    try:
        for name, broker in domain.brokers.items():
            try:
                connected = broker.ping()
                statuses[name] = STATUS_OK if connected else STATUS_UNAVAILABLE
                if not connected:
                    all_ok = False
            except Exception:  # One failing broker must not stop the other checks.
                logger.debug("Broker %s health check failed", name, exc_info=True)
                statuses[name] = STATUS_UNAVAILABLE
                all_ok = False
    except Exception:  # A health check reports a failure and never raises.
        logger.debug("Error iterating brokers", exc_info=True)
        statuses["_error"] = STATUS_UNAVAILABLE
        all_ok = False
    return statuses, all_ok


def check_event_store(domain: Domain) -> tuple[str, bool]:
    """Return the ping status of the event store and whether it is ok."""
    try:
        store = domain.event_store
        if store._adapter is None or not store.ping():
            return STATUS_UNAVAILABLE, False
        return STATUS_OK, True
    except Exception:  # A health check reports a failure and never raises.
        logger.debug("Event store health check failed", exc_info=True)
        return STATUS_UNAVAILABLE, False


def check_caches(domain: Domain) -> tuple[dict[str, str], bool]:
    """Return the ping status of each cache and whether all are ok.

    A cache without a ``ping`` method counts as ok.
    """
    statuses: dict[str, str] = {}
    all_ok = True
    try:
        for name, cache in domain.caches.items():
            try:
                if hasattr(cache, "ping"):
                    ok = cache.ping()
                    statuses[name] = STATUS_OK if ok else STATUS_UNAVAILABLE
                    if not ok:
                        all_ok = False
                else:
                    statuses[name] = STATUS_OK
            except Exception:  # One failing cache must not stop the other checks.
                logger.debug("Cache %s health check failed", name, exc_info=True)
                statuses[name] = STATUS_UNAVAILABLE
                all_ok = False
    except Exception:  # A health check reports a failure and never raises.
        logger.debug("Error iterating caches", exc_info=True)
        statuses["_error"] = STATUS_UNAVAILABLE
        all_ok = False
    return statuses, all_ok
