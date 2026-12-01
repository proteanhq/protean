"""FastAPI router with health check endpoints for a Protean domain."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from protean.utils.health import (
    STATUS_DEGRADED,
    STATUS_OK,
    check_brokers,
    check_caches,
    check_event_store,
    check_providers,
)

if TYPE_CHECKING:
    from protean.domain import Domain


def create_health_router(
    domain: Domain,
    *,
    prefix: str = "",
    tags: list[str | Enum] | None = None,
) -> APIRouter:
    """Create a router with ``/healthz``, ``/livez`` and ``/readyz`` endpoints.

    ``/readyz`` checks the domain's database providers, brokers, event store and
    caches. It returns a JSON report of each check.

    Args:
        domain: An initialised Protean domain.
        prefix: URL prefix for the health endpoints.
        tags: OpenAPI tags for the endpoints. Defaults to ``["health"]``.

    Example::

        app = FastAPI()
        app.include_router(create_health_router(domain))

        # Or with a prefix:
        app.include_router(create_health_router(domain, prefix="/api"))
    """
    router = APIRouter(prefix=prefix, tags=tags or ["health"])

    @router.get("/healthz")
    @router.get("/livez")
    async def liveness() -> JSONResponse:
        """Report that the application process is alive."""
        return JSONResponse(
            status_code=200,
            content={
                "status": STATUS_OK,
                "checks": {"application": "running"},
            },
        )

    @router.get("/readyz")
    async def readiness() -> JSONResponse:
        """Report whether every infrastructure dependency is reachable."""
        checks: dict[str, Any] = {}
        all_ok = True

        with domain.domain_context():
            provider_statuses, providers_ok = check_providers(domain)
            checks["providers"] = provider_statuses
            if not providers_ok:
                all_ok = False

            broker_statuses, brokers_ok = check_brokers(domain)
            checks["brokers"] = broker_statuses
            if not brokers_ok:
                all_ok = False

            es_status, es_ok = check_event_store(domain)
            checks["event_store"] = es_status
            if not es_ok:
                all_ok = False

            cache_statuses, caches_ok = check_caches(domain)
            checks["caches"] = cache_statuses
            if not caches_ok:
                all_ok = False

        status = STATUS_OK if all_ok else STATUS_DEGRADED
        code = 200 if all_ok else 503

        return JSONResponse(
            status_code=code,
            content={"status": status, "checks": checks},
        )

    return router
