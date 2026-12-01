"""Domain context middleware for FastAPI applications.

Automatically pushes the correct Protean domain context per HTTP request
based on URL path prefix matching. Essential for multi-domain applications
where different URL paths map to different bounded contexts.

Also emits one wide event per HTTP request on the ``protean.access.http``
logger, capturing the request envelope (method, path, status, duration),
the request/correlation IDs, and the domain commands dispatched during
the request.

Usage::

    from protean.integrations.fastapi import DomainContextMiddleware

    app.add_middleware(
        DomainContextMiddleware,
        route_domain_map={
            "/customers": identity_domain,
            "/products": catalogue_domain,
        },
    )
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from typing import Any
from uuid import uuid4

import structlog
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp
from typing_extensions import override

from protean.domain import Domain
from protean.integrations.logging import LOG_RECORD_RESERVED_ATTRS
from protean.utils.globals import g
from protean.utils.logging import http_access_logger

_CORRELATION_HEADER = "X-Correlation-ID"
_REQUEST_ID_HEADER = "X-Request-ID"
_FORWARDED_FOR_HEADER = "x-forwarded-for"
_USER_AGENT_HEADER = "user-agent"

# Cap overly-large User-Agent strings so operators cannot accidentally blow
# up log storage with a crafted header. Matches the issue spec (256 chars).
_USER_AGENT_MAX_CHARS = 256

# Cap client-supplied request/correlation IDs at a generous limit so that
# a malformed or malicious header cannot balloon log volume or trip
# downstream header-size validators. Well-formed identifiers (UUID,
# hex, snowflake) all fit comfortably under 200 characters.
_ID_HEADER_MAX_CHARS = 200


def _sanitize_id_header(value: str | None) -> str | None:
    """Strip and truncate a client-supplied ID header.

    Returns ``None`` when the input is ``None`` or empty after stripping,
    otherwise the first :data:`_ID_HEADER_MAX_CHARS` characters of the
    trimmed value. Preserves the original token form so operators can
    still match it in their log aggregator.
    """
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return trimmed[:_ID_HEADER_MAX_CHARS]


# Keys that the middleware fills in itself. Application-provided context
# bound via ``bind_event_context`` must not silently overwrite them.
_HTTP_FRAMEWORK_FIELDS = frozenset(
    {
        "http_method",
        "http_path",
        "http_status",
        "http_duration_ms",
        "route_name",
        "route_pattern",
        "request_id",
        "correlation_id",
        "commands_dispatched",
        "commands_dispatched_count",
        "client_ip",
        "user_agent",
        "http_request_headers",
        "http_response_headers",
        "error_type",
        "error_message",
    }
)


class DomainContextMiddleware(BaseHTTPMiddleware):
    """ASGI middleware that activates the right Protean domain context per request.

    For each request, the middleware pushes the context of the domain whose
    path prefix is the longest match, and pops it when the request ends. A
    request that matches no prefix runs without a domain context.

    When a domain is active, the middleware reads ``X-Correlation-ID``, falling
    back to ``X-Request-ID``, or generates an ID when neither header is set. It
    stores the ID in ``g.request_correlation_id``, where
    :meth:`CommandProcessor.enrich` uses it as the default correlation ID. The
    response carries the correlation ID that was used in ``X-Correlation-ID``.
    Every response carries ``X-Request-ID``.

    The middleware also emits one wide event per request on the
    ``protean.access.http`` logger: INFO for 2xx and 3xx, WARNING for 4xx,
    ERROR for 5xx. The event carries the request details, the commands
    dispatched during the request, and the request and correlation IDs.

    Args:
        app: The ASGI application (injected by Starlette).
        route_domain_map: Dict mapping URL path prefixes to Domain instances.
        resolver: Optional custom callable that maps a URL path to a Domain
            (or None). When provided, ``route_domain_map`` is ignored.
        emit_http_wide_event: When ``True``, emit one wide event per request
            on ``protean.access.http``. When ``False``, emit none. When
            ``None`` (default), defer to ``[logging.http].enabled`` on the
            resolved domain's config.
        exclude_paths: Iterable of exact request paths to exclude from wide
            event emission (e.g. ``["/healthz", "/readyz"]``). When ``None``
            (default), defer to ``[logging.http].exclude_paths``.
        log_request_headers: When ``True``, include the request headers dict
            in the wide event (redacted by the framework's redaction filter).
            When ``None`` (default), defer to ``[logging.http].log_request_headers``.
        log_response_headers: When ``True``, include the response headers dict
            in the wide event. When ``None`` (default), defer to
            ``[logging.http].log_response_headers``.

    Raises:
        ValueError: If neither ``route_domain_map`` nor ``resolver`` is given.
    """

    def __init__(
        self,
        app: ASGIApp,
        route_domain_map: dict[str, Domain] | None = None,
        resolver: Callable[[str], Domain | None] | None = None,
        emit_http_wide_event: bool | None = None,
        exclude_paths: Iterable[str] | None = None,
        log_request_headers: bool | None = None,
        log_response_headers: bool | None = None,
    ) -> None:
        super().__init__(app)

        if resolver is None and not route_domain_map:
            raise ValueError(
                "DomainContextMiddleware requires either route_domain_map or resolver"
            )

        # Sort by prefix length descending for longest-prefix-first matching
        self._route_domain_map = (
            dict(
                sorted(route_domain_map.items(), key=lambda x: len(x[0]), reverse=True)
            )
            if route_domain_map
            else {}
        )
        self._resolver = resolver

        # Explicit middleware overrides win over per-domain [logging.http]
        # config values; a ``None`` override defers to the domain config.
        self._emit_http_wide_event_override = emit_http_wide_event
        self._exclude_paths_override = (
            frozenset(exclude_paths) if exclude_paths is not None else None
        )
        self._log_request_headers_override = log_request_headers
        self._log_response_headers_override = log_response_headers

        # Pick a "fallback" domain for sourcing [logging.http] config when no
        # request-specific domain is resolvable (unmapped paths, resolver-only
        # setups). The first registered domain is a stable choice — most
        # FastAPI apps only use one domain.
        self._default_domain: Domain | None = next(
            iter(self._route_domain_map.values()), None
        )

    def _resolve_domain(self, path: str) -> Domain | None:
        """Resolve a URL path to a Domain instance."""
        if self._resolver:
            return self._resolver(path)

        for prefix, domain in self._route_domain_map.items():
            if path.startswith(prefix):
                return domain

        return None

    @staticmethod
    def _extract_correlation_id(request: Request) -> str | None:
        """Extract correlation ID from request headers.

        Checks ``X-Correlation-ID`` first, then falls back to ``X-Request-ID``.
        Returns ``None`` when neither header is present. Values are
        whitespace-stripped and truncated to :data:`_ID_HEADER_MAX_CHARS`
        so a malformed or oversized client-supplied header cannot balloon
        log volume.
        """
        raw = request.headers.get(_CORRELATION_HEADER) or request.headers.get(
            _REQUEST_ID_HEADER
        )
        return _sanitize_id_header(raw)

    def _resolve_http_logging_config(
        self, request_domain: Domain | None
    ) -> dict[str, Any]:
        """Build the effective HTTP logging config for this request.

        Explicit middleware constructor overrides win; otherwise the
        resolved domain's ``[logging.http]`` section is used, falling back
        to the middleware's default domain, and finally built-in defaults.
        """
        domain = request_domain or self._default_domain
        domain_cfg: dict[str, Any] = (
            (domain.config.get("logging", {}) or {}).get("http", {}) or {}
            if domain is not None
            else {}
        )

        def _pick(override: Any, key: str, default: Any) -> Any:
            return override if override is not None else domain_cfg.get(key, default)

        exclude_paths = _pick(self._exclude_paths_override, "exclude_paths", [])
        if not isinstance(exclude_paths, frozenset):
            exclude_paths = frozenset(exclude_paths)

        return {
            "enabled": bool(
                _pick(self._emit_http_wide_event_override, "enabled", True)
            ),
            "exclude_paths": exclude_paths,
            "log_request_headers": bool(
                _pick(self._log_request_headers_override, "log_request_headers", False)
            ),
            "log_response_headers": bool(
                _pick(
                    self._log_response_headers_override, "log_response_headers", False
                )
            ),
        }

    @override
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        """Push domain context for the request and forward to the next handler."""
        domain = self._resolve_domain(request.url.path)
        correlation_id = self._extract_correlation_id(request)
        request_id = (
            _sanitize_id_header(request.headers.get(_REQUEST_ID_HEADER)) or uuid4().hex
        )

        http_config = self._resolve_http_logging_config(domain)
        emit_wide_event = http_config["enabled"] and (
            request.url.path not in http_config["exclude_paths"]
        )

        started_at = time.perf_counter()
        commands_dispatched: list[str] = []
        # ``http_extras`` is mutated by reference through ``g`` so that
        # ``bind_event_context`` calls made inside the endpoint are visible
        # back here. Starlette runs ``call_next`` in a child asyncio task
        # whose ``contextvars`` copy is not observable from the parent, so
        # structlog bindings alone would be lost at the HTTP boundary.
        http_extras: dict[str, Any] = {}

        ctx = domain.domain_context() if domain is not None else nullcontext()
        with ctx:
            if domain is not None:
                if correlation_id is None:
                    correlation_id = uuid4().hex
                g.request_correlation_id = correlation_id
                # ``ProteanCorrelationFilter`` reads ``g.correlation_id`` to
                # tag log records with the same correlation_id that domain
                # wide events inherit from message metadata.
                g.correlation_id = correlation_id
                g._http_commands_dispatched = commands_dispatched
                g._http_wide_event_extras = http_extras

            response, status_code, error_info = await self._run_endpoint(
                request, call_next
            )

            # Unhandled exceptions produce no response; synthesise a plain 500
            # here so ``X-Request-ID`` (and ``X-Correlation-ID`` when a domain
            # is active) are always echoed back. Returning from the middleware
            # pre-empts Starlette's ``ServerErrorMiddleware``, which would
            # otherwise strip our request-scoped headers.
            if response is None:
                response = PlainTextResponse(
                    "Internal Server Error",
                    status_code=status_code,
                )

            response.headers[_REQUEST_ID_HEADER] = request_id
            if domain is not None:
                # Prefer the correlation id command processing actually used
                # (set by CommandProcessor.enrich), falling back to the
                # request-supplied one when no command ran. ``correlation_id``
                # is guaranteed non-None in this branch because the block
                # above auto-generates one when absent.
                assert correlation_id is not None
                used_id: str = getattr(g, "used_correlation_id", None) or correlation_id
                response.headers[_CORRELATION_HEADER] = used_id

        if emit_wide_event:
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            # Merge structlog contextvars (parent-task bindings) with the
            # extras dict shared through ``g`` (child-task bindings from
            # ``bind_event_context``). Child-task writes win on conflict.
            app_context = {
                **structlog.contextvars.get_contextvars(),
                **http_extras,
            }
            self._emit_http_wide_event(
                request=request,
                response=response,
                status_code=status_code,
                duration_ms=duration_ms,
                request_id=request_id,
                correlation_id=correlation_id,
                commands_dispatched=commands_dispatched,
                error_info=error_info,
                app_context=app_context,
                config=http_config,
            )
        elif error_info is not None:
            # No wide event records the error, so log it here.
            logging.getLogger(__name__).error(
                "Unhandled error in %s %s",
                request.method,
                request.url.path,
                exc_info=(type(error_info), error_info, error_info.__traceback__),
            )

        return response

    @staticmethod
    async def _run_endpoint(
        request: Request,
        call_next: Callable[[Request], Any],
    ) -> tuple[Response | None, int, Exception | None]:
        """Run the downstream handler and normalise the result.

        Returns a ``(response, status_code, error)`` tuple. When the
        downstream raises, ``response`` is ``None``, ``status_code`` is
        ``500``, and ``error`` carries the exception so the caller can log
        it. The caller answers with a plain 500 response. ``Exception`` is caught (not
        ``BaseException``) so ``SystemExit`` and ``KeyboardInterrupt`` still
        propagate immediately as intended.
        """
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - the caller logs it and answers 500
            return None, 500, exc
        return response, response.status_code, None

    @staticmethod
    def _client_ip(request: Request) -> str:
        """Return the client address to record on the HTTP wide event."""
        # Prefer X-Forwarded-For (first hop) to capture the original
        # client when a reverse proxy is in front, falling back to the
        # direct peer recorded by Starlette.
        forwarded = request.headers.get(_FORWARDED_FOR_HEADER)
        if forwarded:
            return forwarded.split(",", 1)[0].strip()
        if request.client is not None:
            return request.client.host or ""
        return ""

    @staticmethod
    def _log_http_wide_event(
        extra: dict[str, Any], status_code: int, error_info: Exception | None
    ) -> None:
        """Log the wide event at a level chosen by the error and status code."""
        if error_info is not None:
            extra["error_type"] = type(error_info).__name__
            extra["error_message"] = str(error_info)[:256]
            http_access_logger.error(
                "access.http_failed",
                extra=extra,
                exc_info=(type(error_info), error_info, error_info.__traceback__),
            )
        elif status_code >= 500:
            http_access_logger.error("access.http_failed", extra=extra)
        elif status_code >= 400:
            http_access_logger.warning("access.http_completed", extra=extra)
        else:
            http_access_logger.info("access.http_completed", extra=extra)

    @staticmethod
    def _emit_http_wide_event(
        *,
        request: Request,
        response: Response | None,
        status_code: int,
        duration_ms: float,
        request_id: str,
        correlation_id: str | None,
        commands_dispatched: list[str],
        error_info: Exception | None,
        app_context: dict[str, Any],
        config: dict[str, Any],
    ) -> None:
        """Build and log the HTTP wide event.

        Never raises — emission failures fall back to a DEBUG log on the
        internal logger so broken observability cannot crash an otherwise
        successful request. When the request failed, the endpoint error is
        then logged at ERROR on the same logger.
        """
        try:
            route = request.scope.get("route")
            route_name = getattr(route, "name", "") or ""
            route_pattern = getattr(route, "path", "") or ""

            client_ip = DomainContextMiddleware._client_ip(request)
            user_agent = (request.headers.get(_USER_AGENT_HEADER) or "")[
                :_USER_AGENT_MAX_CHARS
            ]

            # Start from app-provided context so ``bind_event_context``
            # fields land on the wide event — but strip any keys that
            # collide with framework-reserved names or stdlib LogRecord
            # attributes, to avoid silent overwrites and KeyError on the
            # logging side.
            forbidden = _HTTP_FRAMEWORK_FIELDS | LOG_RECORD_RESERVED_ATTRS
            extra: dict[str, Any] = {
                k: v for k, v in app_context.items() if k not in forbidden
            }
            extra.update(
                {
                    "http_method": request.method,
                    "http_path": request.url.path,
                    "http_status": status_code,
                    "http_duration_ms": duration_ms,
                    "route_name": route_name,
                    "route_pattern": route_pattern,
                    "request_id": request_id,
                    "correlation_id": correlation_id or "",
                    "commands_dispatched": list(commands_dispatched),
                    "commands_dispatched_count": len(commands_dispatched),
                    "client_ip": client_ip,
                    "user_agent": user_agent,
                }
            )

            if config["log_request_headers"]:
                extra["http_request_headers"] = dict(request.headers)
            if config["log_response_headers"] and response is not None:
                extra["http_response_headers"] = dict(response.headers)

            DomainContextMiddleware._log_http_wide_event(extra, status_code, error_info)
        except Exception:  # a failed access log must not break the response
            logger = logging.getLogger(__name__)
            logger.debug("http_wide_event_emission_failed", exc_info=True)
            # The wide event never recorded the endpoint error, so log it here.
            if error_info is not None:
                logger.error(
                    "Unhandled error in %s %s",
                    request.method,
                    request.url.path,
                    exc_info=(type(error_info), error_info, error_info.__traceback__),
                )
