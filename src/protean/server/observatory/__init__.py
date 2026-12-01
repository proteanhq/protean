"""FastAPI server that monitors the message pipeline of one or more Protean domains.

The Observatory runs on its own port, 9000 by default, apart from the application's
API server.
"""

import asyncio
import ipaddress
import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from protean.domain import Domain

from .api import create_api_router
from .metrics import create_metrics_endpoint
from .routes import create_all_routes
from .sse import create_sse_endpoint

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"


class _GracefulShutdownMiddleware:
    """Absorb the CancelledError that uvicorn raises in open SSE connections at shutdown.

    Starlette would otherwise log the error as an unhandled exception with a
    traceback.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except asyncio.CancelledError:
            # After the response has started, this handler sends an empty
            # final body. Uvicorn then logs no incomplete response.
            if response_started:
                try:
                    await send(
                        {"type": "http.response.body", "body": b"", "more_body": False}
                    )
                except Exception as exc:  # noqa: BLE001 - the client is gone during shutdown
                    logger.debug("Could not end the response on shutdown: %r", exc)


class Observatory:
    """Serve dashboards, a REST API, an SSE stream and Prometheus metrics for domains.

    Args:
        domains: The domains to observe.
        title: The title of the FastAPI app.
        enable_cors: Whether to add CORS middleware.
        cors_origins: The allowed CORS origins. The Observatory allows every
            origin when the value is ``None`` or an empty list.
    """

    def __init__(
        self,
        domains: list[Domain],
        title: str = "Protean Observatory",
        enable_cors: bool = True,
        cors_origins: list[str] | None = None,
    ) -> None:
        self.domains = domains
        self.title = title
        self.enable_cors = enable_cors
        self.cors_origins = cors_origins or ["*"]

        self.templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

        self.app = FastAPI(
            title=self.title,
            description="Real-time message flow observability for Protean applications",
            docs_url=None,
            redoc_url=None,
        )

        self._setup_middleware()
        self._setup_routes()

    def _setup_middleware(self) -> None:
        if self.enable_cors:
            self.app.add_middleware(
                CORSMiddleware,
                allow_origins=self.cors_origins,
                allow_credentials=True,
                allow_methods=["*"],
                allow_headers=["*"],
            )

        # Starlette calls the middleware added last first. This middleware
        # must catch errors from every other layer, including Starlette's
        # StreamingResponse.
        self.app.add_middleware(_GracefulShutdownMiddleware)

    def _setup_routes(self) -> None:
        self.app.mount(
            "/static",
            StaticFiles(directory=str(_STATIC_DIR)),
            name="static",
        )

        page_router, new_api_router = create_all_routes(self.domains, self.templates)
        self.app.include_router(page_router)

        api_router = create_api_router(self.domains)
        self.app.include_router(api_router, prefix="/api")
        self.app.include_router(new_api_router, prefix="/api")

        sse_endpoint = create_sse_endpoint(self.domains)
        self.app.add_api_route("/stream", sse_endpoint, methods=["GET"])

        metrics_endpoint = create_metrics_endpoint(self.domains)
        self.app.add_api_route("/metrics", metrics_endpoint, methods=["GET"])

    @staticmethod
    def _is_loopback_host(host: str) -> bool:
        """Return whether ``host`` is reachable only from this machine.

        The check accepts every loopback address, in the whole ``127.0.0.0/8``
        range and any spelling of ``::1``, and the literal ``localhost``. Any
        other host, including ``0.0.0.0`` and ``::``, counts as exposed.
        """
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def run(self, host: str = "127.0.0.1", port: int = 9000) -> None:
        """Run the Observatory server with uvicorn.

        The Observatory has no authentication and exposes domain internals and
        DLQ management endpoints. Binding it to a non-loopback address logs a
        warning.
        """
        if not self._is_loopback_host(host):
            logger.warning(
                "Observatory is binding to %s, reachable beyond this host. It "
                "has no authentication and exposes domain internals and DLQ "
                "management endpoints. Restrict it to a trusted network behind "
                "an authenticating reverse proxy.",
                host,
            )
        logger.info(f"Starting Protean Observatory on {host}:{port}")
        uvicorn.run(self.app, host=host, port=port)


def create_observatory_app(
    domains: list[Domain],
    title: str = "Protean Observatory",
) -> FastAPI:
    """Return the FastAPI app of a new Observatory, for uvicorn to serve."""
    observatory = Observatory(domains=domains, title=title)
    return observatory.app
