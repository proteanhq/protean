"""Page routes for the Observatory, one Jinja2 template per page.

Each route renders the initial page. JavaScript on the page then updates it live
through SSE and polling.
"""

import logging
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.templating import Jinja2Templates

from protean.domain import Domain

logger = logging.getLogger(__name__)


def _get_domain_names(domains: list[Domain]) -> list[str]:
    return [d.name for d in domains]


def create_page_router(
    domains: list[Domain],
    templates: Jinja2Templates,
) -> APIRouter:
    """Return a router with one route per Observatory page."""
    router = APIRouter()
    domain_names = _get_domain_names(domains)

    def _ctx(active_page: str, **extra: Any) -> dict[str, Any]:
        return {
            "domains": domain_names,
            "active_page": active_page,
            **extra,
        }

    @router.get("/")
    async def overview(request: Request) -> Response:
        """Render the landing page that shows overall system health."""
        return templates.TemplateResponse(request, "overview.html", _ctx("overview"))

    @router.get("/handlers")
    async def handlers(request: Request) -> Response:
        """Render the operational view of every message handler."""
        return templates.TemplateResponse(request, "handlers.html", _ctx("handlers"))

    @router.get("/processes")
    async def processes(request: Request) -> Response:
        """Render the view of long-running process managers and sagas."""
        return templates.TemplateResponse(request, "processes.html", _ctx("processes"))

    @router.get("/eventstore")
    async def eventstore(request: Request) -> Response:
        """Render event store health and stream statistics."""
        return templates.TemplateResponse(
            request, "eventstore.html", _ctx("eventstore")
        )

    @router.get("/timeline")
    async def timeline(request: Request) -> Response:
        """Render domain events and commands in time order."""
        return templates.TemplateResponse(request, "timeline.html", _ctx("timeline"))

    @router.get("/infrastructure")
    async def infrastructure(request: Request) -> Response:
        """Render the health of infrastructure dependencies."""
        return templates.TemplateResponse(
            request, "infrastructure.html", _ctx("infrastructure")
        )

    @router.get("/messages")
    async def messages(request: Request) -> Response:
        """Render failed messages and dead-letter queue messages."""
        return templates.TemplateResponse(request, "messages.html", _ctx("messages"))

    @router.get("/domain")
    async def domain(request: Request) -> Response:
        """Render the domain topology, event flows and process managers."""
        return templates.TemplateResponse(request, "domain.html", _ctx("domain"))

    return router
