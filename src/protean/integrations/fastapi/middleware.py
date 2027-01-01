"""Middleware that activates a Protean domain context for FastAPI requests."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from typing import Any, override
from uuid import uuid4

import structlog
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp

from protean.domain import Domain
from protean.integrations.logging import LOG_RECORD_RESERVED_ATTRS
from protean.utils.globals import g
from protean.utils.logging import (
    _handler_status,
    _mark_serving,
    _use_logging_config_of,
    http_access_logger,
)

_CORRELATION_HEADER = "X-Correlation-ID"
_REQUEST_ID_HEADER = "X-Request-ID"
_FORWARDED_FOR_HEADER = "x-forwarded-for"
_USER_AGENT_HEADER = "user-agent"

# The cap stops a crafted User-Agent header from filling log storage.
_USER_AGENT_MAX_CHARS = 256

# The cap limits client request and correlation IDs. Without it, a malformed or
# malicious header could inflate log volume or fail downstream header-size
# checks. Well-formed IDs (UUID, hex, snowflake) all fit well under 200
# characters.
_ID_HEADER_MAX_CHARS = 200


def _sanitize_id_header(value: str | None) -> str | None:
    """Return a client ID header stripped and cut to ``_ID_HEADER_MAX_CHARS``.

    The value keeps its original form, so operators can still match it in their
    log aggregator.
    """
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return trimmed[:_ID_HEADER_MAX_CHARS]


# The middleware fills in these keys itself. The application's
# ``bind_event_context`` calls must not overwrite them without notice.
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

    For each request, the middleware pushes the context of the domain with the
    longest matching path prefix. It pops the context when the request ends. A
    request that matches no prefix runs without a domain context. An app with
    several domains maps each URL path to its bounded context this way.

    When a domain is active, the middleware reads ``X-Correlation-ID``, with
    ``X-Request-ID`` as the fallback. It generates an ID when neither header is
    set. It stores the ID in ``g.request_correlation_id``, where
    :meth:`CommandProcessor.enrich` uses it as the default correlation ID. The
    response carries the correlation ID that was used in ``X-Correlation-ID``.
    Every response carries ``X-Request-ID``.

    The middleware also emits one wide event per request on the
    ``protean.access.http`` logger. The level is INFO for 2xx and 3xx, WARNING for
    4xx and ERROR for 5xx. The event carries the request method, path, status and
    duration, the commands dispatched during the request, and the request and
    correlation IDs. Its correlation ID is the one in the response header. The
    ``protean.access`` events of handlers that run in the request's domain context
    carry the same request ID.

    A request that takes longer than ``[logging].slow_handler_threshold_ms`` to
    start a response below 500 gets ``status="slow"`` on its wide event. That value
    replaces a ``status`` the application bound. A threshold of ``0`` turns this off.

    Args:
        app: The ASGI application, which Starlette passes in.
        route_domain_map: Maps URL path prefixes to domains.
        resolver: Maps a URL path to a domain or None. When given, the middleware
            ignores ``route_domain_map``.
        emit_http_wide_event: ``True`` emits one wide event per request on
            ``protean.access.http``, and ``False`` emits none. ``None`` defers to
            ``[logging.http].enabled`` in the resolved domain's config.
        exclude_paths: Exact request paths that emit no wide event, such as
            ``["/healthz", "/readyz"]``. ``None`` defers to
            ``[logging.http].exclude_paths``.
        log_request_headers: ``True`` adds the request headers to the wide event,
            redacted by the framework's redaction filter. ``None`` defers to
            ``[logging.http].log_request_headers``.
        log_response_headers: ``True`` adds the response headers to the wide
            event. ``None`` defers to ``[logging.http].log_response_headers``.

    Raises:
        ValueError: If neither ``route_domain_map`` nor ``resolver`` is given.

    Example::

        from protean.integrations.fastapi import DomainContextMiddleware

        app.add_middleware(
            DomainContextMiddleware,
            route_domain_map={
                "/customers": identity_domain,
                "/products": catalogue_domain,
            },
        )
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

        # Sorting longest first makes ``_resolve_domain`` pick the longest match.
        self._route_domain_map = (
            dict(
                sorted(route_domain_map.items(), key=lambda x: len(x[0]), reverse=True)
            )
            if route_domain_map
            else {}
        )
        self._resolver = resolver

        self._emit_http_wide_event_override = emit_http_wide_event
        self._exclude_paths_override = (
            frozenset(exclude_paths) if exclude_paths is not None else None
        )
        self._log_request_headers_override = log_request_headers
        self._log_response_headers_override = log_response_headers

        # A request that resolves to no domain takes its ``[logging.http]`` config
        # from this domain. It also takes its slow threshold from this domain when
        # no outer domain context is active. The map is sorted, so this is the
        # domain with the longest prefix. A resolver-only setup has none.
        self._default_domain: Domain | None = next(
            iter(self._route_domain_map.values()), None
        )

    def _resolve_domain(self, path: str) -> Domain | None:
        if self._resolver:
            return self._resolver(path)

        for prefix, domain in self._route_domain_map.items():
            if path.startswith(prefix):
                return domain

        return None

    @staticmethod
    def _extract_correlation_id(request: Request) -> str | None:
        raw = request.headers.get(_CORRELATION_HEADER) or request.headers.get(
            _REQUEST_ID_HEADER
        )
        return _sanitize_id_header(raw)

    def _resolve_http_logging_config(
        self, request_domain: Domain | None
    ) -> dict[str, Any]:
        """Return the HTTP logging config for a request.

        A constructor override wins. Without one, the value comes from the
        ``[logging.http]`` section of the request's domain. A request with no domain
        reads the default domain's section instead. A key missing from that section
        takes its built-in default.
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

    def _logging_config_scope(
        self, request_domain: Domain | None
    ) -> AbstractContextManager[None]:
        """Make a request with no domain read ``[logging]`` from the default domain.

        An active outer domain context takes precedence over the default domain.
        """
        if request_domain is None and self._default_domain is not None:
            return _use_logging_config_of(self._default_domain)
        return nullcontext()

    @override
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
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
        # The endpoint's ``bind_event_context`` calls write into ``http_extras``
        # through ``g``. Starlette runs ``call_next`` in a child asyncio task. The
        # parent cannot see that task's ``contextvars`` copy, so structlog
        # bindings alone would be lost at the HTTP boundary.
        http_extras: dict[str, Any] = {}

        ctx = domain.domain_context() if domain is not None else nullcontext()
        with _mark_serving(), ctx:
            if domain is not None:
                if correlation_id is None:
                    correlation_id = uuid4().hex
                g.request_correlation_id = correlation_id
                # ``ProteanCorrelationFilter`` tags log records with
                # ``g.correlation_id``. Domain wide events inherit the same ID
                # from message metadata.
                g.correlation_id = correlation_id
                # ``access_log_handler`` adds this ID to the domain wide events.
                g._http_request_id = request_id
                g._http_commands_dispatched = commands_dispatched
                g._http_wide_event_extras = http_extras

            response, status_code, error_info = await self._run_endpoint(
                request, call_next
            )

            # An unhandled exception leaves no response. A plain 500 built here
            # still echoes ``X-Request-ID``, and ``X-Correlation-ID`` when a domain
            # is active. Returning from the middleware pre-empts Starlette's
            # ``ServerErrorMiddleware``, which would strip the request-scoped
            # headers.
            if response is None:
                response = PlainTextResponse(
                    "Internal Server Error",
                    status_code=status_code,
                )

            response.headers[_REQUEST_ID_HEADER] = request_id
            if domain is not None:
                # Command processing sets ``g.used_correlation_id`` through
                # ``CommandProcessor.enrich``. When no command ran, the request's
                # ID applies. The block above generates an ID when none came in,
                # so ``correlation_id`` is never None here.
                assert correlation_id is not None
                used_id: str = getattr(g, "used_correlation_id", None) or correlation_id
                response.headers[_CORRELATION_HEADER] = used_id
                # The records below carry the ID that the response reports.
                # ``ProteanCorrelationFilter`` reads it from ``g``, so they are
                # logged before the domain context closes.
                correlation_id = g.correlation_id = used_id

            if emit_wide_event:
                duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
                # The structlog contextvars hold the parent task's bindings, and
                # ``http_extras`` holds the endpoint task's ``bind_event_context``
                # bindings. The endpoint task's values win on a conflict.
                app_context = {
                    **structlog.contextvars.get_contextvars(),
                    **http_extras,
                }
                with self._logging_config_scope(domain):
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
        """Return ``(response, status_code, error)`` from the downstream handler.

        When the handler raises, the result is ``(None, 500, exc)``, and the caller
        logs the error and answers with a plain 500 response. The method catches
        ``Exception`` only, so ``SystemExit`` and ``KeyboardInterrupt`` still
        propagate at once.
        """
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - the caller logs it and answers 500
            return None, 500, exc
        return response, response.status_code, None

    @staticmethod
    def _client_ip(request: Request) -> str:
        """Return the client address to record on the HTTP wide event."""
        # Behind a reverse proxy, the first X-Forwarded-For hop is the original
        # client. Without the header, Starlette's direct peer applies.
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
        """Build and log the HTTP wide event without raising.

        When the emission fails, the method logs the failure at DEBUG on the
        internal logger. Broken observability then cannot crash a request that
        otherwise succeeded. When the request failed, the method then logs the
        endpoint error at ERROR on the same logger.
        """
        try:
            route = request.scope.get("route")
            route_name = getattr(route, "name", "") or ""
            route_pattern = getattr(route, "path", "") or ""

            client_ip = DomainContextMiddleware._client_ip(request)
            user_agent = (request.headers.get(_USER_AGENT_HEADER) or "")[
                :_USER_AGENT_MAX_CHARS
            ]

            # The wide event carries the ``bind_event_context`` fields, minus keys
            # that clash with framework fields or stdlib ``LogRecord`` attributes.
            # Such a key would overwrite a value without notice or make logging
            # raise KeyError.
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

            # The tail sampler's slow rule matches on this field. A 5xx gets no
            # ``status``, because the error rule matches its log level.
            if status_code < 500 and _handler_status(error_info, duration_ms) == "slow":
                extra["status"] = "slow"

            if config["log_request_headers"]:
                extra["http_request_headers"] = dict(request.headers)
            if config["log_response_headers"] and response is not None:
                extra["http_response_headers"] = dict(response.headers)

            DomainContextMiddleware._log_http_wide_event(extra, status_code, error_info)
        except Exception:  # A failed access log must not break the response.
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
