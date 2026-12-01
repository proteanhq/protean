"""FastAPI routers for the Observatory pages and its extra API endpoints."""

from fastapi import APIRouter
from fastapi.templating import Jinja2Templates

from protean.domain import Domain

from .domain import create_domain_router
from .eventstore import create_eventstore_router
from .handlers import create_handlers_router
from .infrastructure import create_infrastructure_router
from .pages import create_page_router
from .processes import create_processes_router
from .timeline import create_timeline_router


def create_all_routes(
    domains: list[Domain],
    templates: Jinja2Templates,
) -> tuple[APIRouter, APIRouter]:
    """Return ``(page_router, api_router)`` for the rendered pages and the extra JSON API endpoints."""
    page_router = create_page_router(domains, templates)

    api_router = APIRouter()
    api_router.include_router(create_domain_router(domains))
    api_router.include_router(create_handlers_router(domains))
    api_router.include_router(create_processes_router(domains))
    api_router.include_router(create_eventstore_router(domains))
    api_router.include_router(create_infrastructure_router(domains))
    api_router.include_router(create_timeline_router(domains))

    return page_router, api_router
