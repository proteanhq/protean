"""Observatory API that reports server information and adapter connection health."""

from __future__ import annotations

import logging
import platform
import re
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

import protean

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)

_URI_PATTERN = re.compile(
    r"((?:redis|postgresql|postgres|mysql|sqlite|mongodb|amqp|http|https)"
    r"://)"
    r"([^@]+@)?"
    r"(.+)",
    re.IGNORECASE,
)


def sanitize_config(config: Any) -> Any:
    """Return config with secrets masked for display.

    The function replaces the credentials in a URI with ``***``, as in
    ``***@host``. It replaces the value of a key that contains ``password``,
    ``secret``, ``token`` or ``api_key`` with ``***``.
    """
    if isinstance(config, dict):
        # The recursion stays in this function so that each nested level
        # costs one stack frame.
        return {
            key: "***" if _is_sensitive_key(key) else sanitize_config(value)
            for key, value in config.items()
        }
    elif isinstance(config, str):
        return _mask_uri_credentials(config)
    elif isinstance(config, (list, tuple)):
        return [sanitize_config(item) for item in config]
    else:
        return config


def _is_sensitive_key(key: Any) -> bool:
    lower_key = str(key).lower()
    return any(s in lower_key for s in ("password", "secret", "token", "api_key"))


def _mask_uri_credentials(value: str) -> str:
    match = _URI_PATTERN.match(value)
    if match:
        scheme, _creds, host_path = match.groups()
        return f"{scheme}***@{host_path}" if _creds else value
    return value


def _server_info(domains: list[Domain]) -> dict[str, Any]:
    domain_info = []
    for domain in domains:
        domain_config: dict[str, Any] = {}

        for section in (
            "databases",
            "brokers",
            "event_store",
            "caches",
            "server",
        ):
            value = domain.config.get(section)
            if value is not None:
                domain_config[section] = sanitize_config(
                    dict(value) if hasattr(value, "items") else value
                )

        domain_config["has_outbox"] = getattr(domain, "has_outbox", False)

        domain_info.append(
            {
                "name": domain.name,
                "config": domain_config,
            }
        )

    return {
        "python_version": platform.python_version(),
        "protean_version": protean.__version__,
        "platform": platform.platform(),
        "domains": domain_info,
    }


def _database_status(domain: Domain) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown",
        "provider": "none",
        "details": {},
    }

    db_config = domain.config.get("databases", {})
    if hasattr(db_config, "get"):
        default_config = db_config.get("default", {})
        if hasattr(default_config, "get"):
            result["provider"] = default_config.get("provider", "none")

    try:
        with domain.domain_context():
            provider = domain.databases.get("default")
            if provider is not None:
                result["status"] = "healthy" if provider.ping() else "unhealthy"
            else:
                result["status"] = "not_configured"
    except Exception:  # A fault shows as unhealthy, and the endpoint still returns 200.
        logger.debug("Failed to check database status", exc_info=True)
        result["status"] = "unhealthy"

    return result


def _broker_status(domain: Domain) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown",
        "provider": "none",
        "details": {},
    }

    broker_config = domain.config.get("brokers", {})
    if hasattr(broker_config, "get"):
        default_config = broker_config.get("default", {})
        if hasattr(default_config, "get"):
            result["provider"] = default_config.get("provider", "none")

    try:
        with domain.domain_context():
            broker = domain.brokers.get("default")
            if broker is None:
                result["status"] = "not_configured"
                return result

            stats = broker.health()
            is_connected = stats.get("connected", False)
            details = stats.get("details", {})

            result["status"] = "healthy" if is_connected else "unhealthy"
            result["details"] = {
                "redis_version": details.get("redis_version"),
                "connected_clients": details.get("connected_clients"),
                "used_memory_human": details.get("used_memory_human"),
                "uptime_in_seconds": details.get("uptime_in_seconds"),
                "instantaneous_ops_per_sec": details.get("instantaneous_ops_per_sec"),
                "hit_rate": details.get("hit_rate"),
                "stream_count": (
                    details.get("streams", {}).get("count")
                    if isinstance(details.get("streams"), dict)
                    else None
                ),
                "consumer_group_count": (
                    details.get("consumer_groups", {}).get("count")
                    if isinstance(details.get("consumer_groups"), dict)
                    else None
                ),
            }
    except Exception:  # A fault shows as unhealthy, and the endpoint still returns 200.
        logger.debug("Failed to check broker status", exc_info=True)
        result["status"] = "unhealthy"

    return result


def _event_store_status(domain: Domain) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown",
        "provider": "none",
        "details": {},
    }

    es_config = domain.config.get("event_store", {})
    if hasattr(es_config, "get"):
        result["provider"] = es_config.get("provider", "none")

    try:
        with domain.domain_context():
            store = domain.event_store
            if store._adapter is not None:
                result["status"] = "healthy" if store.ping() else "unhealthy"
            else:
                result["status"] = "not_configured"
    except Exception:  # A fault shows as unhealthy, and the endpoint still returns 200.
        logger.debug("Failed to check event store status", exc_info=True)
        result["status"] = "unhealthy"

    return result


def _cache_status(domain: Domain) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown",
        "provider": "none",
        "details": {},
    }

    cache_config = domain.config.get("caches", {})
    if hasattr(cache_config, "get"):
        default_config = cache_config.get("default", {})
        if hasattr(default_config, "get"):
            result["provider"] = default_config.get("provider", "none")

    try:
        with domain.domain_context():
            caches = domain.caches
            if not caches:
                result["status"] = "not_configured"
                return result

            cache = caches.get("default")
            if cache is None:
                result["status"] = "not_configured"
                return result

            if hasattr(cache, "ping"):
                try:
                    cache.ping()
                    result["status"] = "healthy"
                except Exception as exc:  # noqa: BLE001 - health probe: any fault is "unhealthy"
                    logger.debug("Cache ping failed: %r", exc)
                    result["status"] = "unhealthy"
            else:
                result["status"] = "healthy"
    except Exception:  # A fault shows as unhealthy, and the endpoint still returns 200.
        logger.debug("Failed to check cache status", exc_info=True)
        result["status"] = "unhealthy"

    return result


def create_infrastructure_router(domains: list[Domain]) -> APIRouter:
    """Return the router for the infrastructure status API."""
    router = APIRouter()

    @router.get("/infrastructure/status")
    async def infrastructure_status() -> JSONResponse:
        """Return server information and the connection status of each adapter."""
        # The checks assume that every domain shares the first domain's infrastructure.
        domain = domains[0]

        server = _server_info(domains)

        connections: dict[str, Any] = {
            "database": _database_status(domain),
            "broker": _broker_status(domain),
            "event_store": _event_store_status(domain),
            "cache": _cache_status(domain),
        }

        return JSONResponse(
            content={
                "server": server,
                "connections": connections,
            }
        )

    return router
