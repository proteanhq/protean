"""Instrument a FastAPI app with ``opentelemetry-instrumentation-fastapi``."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from protean.utils.telemetry import (
    get_meter_provider,
    get_tracer_provider,
    init_telemetry,
    instrument_fastapi_app,
)

if TYPE_CHECKING:
    from fastapi import FastAPI

    from protean.domain import Domain

logger = logging.getLogger(__name__)


def instrument_app(
    app: FastAPI,
    domain: Domain,
    *,
    excluded_urls: str | None = None,
    **kwargs: Any,
) -> bool:
    """Instrument ``app`` with OpenTelemetry through the domain's providers.

    Every HTTP request gets a span with the standard HTTP attributes
    (``http.method``, ``http.route``, ``http.status_code``). OpenTelemetry
    propagates the context of the HTTP span to each command or event processing
    span that starts during the request, such as ``protean.command.process``.
    Each of those spans is a child of the HTTP span. The command and handler
    spans then share the trace of the HTTP span.

    The call does nothing unless ``[telemetry].enabled`` is true in the domain
    config. It initializes the domain's telemetry providers when no attempt has
    been made yet. When ``opentelemetry`` is not installed, it logs a warning and
    returns ``False``.

    Args:
        app: The app whose HTTP requests get spans.
        domain: The domain whose tracer and meter providers the spans use.
        excluded_urls: Comma-separated URL patterns to leave out of tracing, such
            as ``"health,ready"``.
        **kwargs: Passed on to ``FastAPIInstrumentor.instrument_app()``.

    Returns:
        ``True`` when the call instrumented ``app``. ``False`` when telemetry is
        disabled, a package is missing, or ``app`` is already instrumented.
    """
    config = domain.config.get("telemetry", {})
    if not config.get("enabled", False):
        return False

    # Returning before ``init_telemetry`` keeps an instrumented app free of side
    # effects.
    if getattr(app, "_is_instrumented_by_opentelemetry", False):
        logger.debug(
            "FastAPI app is already instrumented with OpenTelemetry, skipping."
        )
        return False

    if not getattr(domain, "_otel_init_attempted", False):
        init_telemetry(domain)

    instrument_kwargs: dict[str, Any] = {}
    tracer_provider = get_tracer_provider(domain)
    if tracer_provider is not None:
        instrument_kwargs["tracer_provider"] = tracer_provider
    meter_provider = get_meter_provider(domain)
    if meter_provider is not None:
        instrument_kwargs["meter_provider"] = meter_provider
    if excluded_urls is not None:
        instrument_kwargs["excluded_urls"] = excluded_urls
    instrument_kwargs.update(kwargs)

    if not instrument_fastapi_app(app, **instrument_kwargs):
        return False

    logger.info(
        "FastAPI app instrumented with OpenTelemetry for domain '%s'",
        domain.name,
    )
    return True
