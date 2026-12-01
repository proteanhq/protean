"""Helpers that connect a FastAPI app to a Protean domain."""

try:
    from .exception_handlers import register_exception_handlers
    from .health import create_health_router
    from .middleware import DomainContextMiddleware
    from .telemetry import instrument_app
except ImportError as exc:
    # These submodules import only fastapi, which pulls in starlette. The optional
    # protean[server] extra ships fastapi, so an absent fastapi gets an install
    # hint. A broken fastapi install also raises an ImportError that names
    # "fastapi". The find_spec check re-raises the original error when fastapi is
    # installed. A user who has fastapi never gets a hint to install it.
    from importlib.util import find_spec

    if find_spec("fastapi") is not None:
        raise
    from protean.utils.dependencies import missing_dependency_message

    raise ImportError(
        missing_dependency_message(
            "fastapi",
            "server",
            "The FastAPI integration (protean.integrations.fastapi)",
        )
    ) from exc

__all__ = [
    "DomainContextMiddleware",
    "create_health_router",
    "instrument_app",
    "register_exception_handlers",
]
