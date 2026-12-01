"""Map Protean exceptions to JSON error responses in a FastAPI app."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean.domain.context import has_domain_context
from protean.exceptions import (
    InvalidDataError,
    InvalidOperationError,
    InvalidStateError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.utils.globals import g


def _get_correlation_id() -> str | None:
    """Return the correlation ID of the active domain context, or None without one.

    ``CommandProcessor.enrich()`` sets ``g.used_correlation_id``, and the middleware
    sets ``g.request_correlation_id``.
    """
    if not has_domain_context():
        return None

    return getattr(g, "used_correlation_id", None) or getattr(
        g, "request_correlation_id", None
    )


def _error_body(error: Any, correlation_id: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {"error": error}
    if correlation_id is not None:
        body["correlation_id"] = correlation_id
    return body


def register_exception_handlers(app: FastAPI) -> None:
    """Register handlers on ``app`` that turn Protean exceptions into HTTP responses.

    An error body carries a ``correlation_id`` when ``DomainContextMiddleware``
    activated a domain context for the request. The ID matches the
    ``X-Correlation-ID`` response header, so an API client can match an error to
    its request without reading the headers.
    """

    @app.exception_handler(ValidationError)
    @app.exception_handler(InvalidDataError)
    async def validation_error_handler(
        request: Request, exc: ValidationError | InvalidDataError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=_error_body(exc.messages, _get_correlation_id()),
        )

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=_error_body(str(exc), _get_correlation_id()),
        )

    @app.exception_handler(ObjectNotFoundError)
    async def not_found_handler(
        request: Request, exc: ObjectNotFoundError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content=_error_body(str(exc), _get_correlation_id()),
        )

    @app.exception_handler(InvalidStateError)
    async def invalid_state_handler(
        request: Request, exc: InvalidStateError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content=_error_body(str(exc), _get_correlation_id()),
        )

    @app.exception_handler(InvalidOperationError)
    async def invalid_operation_handler(
        request: Request, exc: InvalidOperationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_body(str(exc), _get_correlation_id()),
        )
