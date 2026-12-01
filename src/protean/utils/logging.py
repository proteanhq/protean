"""Structured logging for Protean applications.

Provides environment-aware structured logging built on structlog. Out of the box:
- JSON output in production/staging, colored console otherwise
- Environment-based log levels (DEBUG development, INFO production and when
  no environment is set, WARNING test)
- Context variable support for enriching logs across async boundaries
- Method call tracing decorator for debugging handlers
- Third-party and framework logger noise suppression
- Optional rotating file handlers
- Wide event access log for handler observability

Typical usage in application code::

    from protean.utils.logging import configure_logging, get_logger

    configure_logging()                          # Console only, auto-detect env
    configure_logging(log_dir="logs")            # + rotating file handlers

    logger = get_logger(__name__)
    logger.info("customer_registered", customer_id="abc-123")

Wide event access log usage::

    from protean.utils.logging import bind_event_context

    class PlaceOrderHandler:
        @handle(PlaceOrder)
        def handle(self, command):
            bind_event_context(user_id=command.user_id, order_total=command.total)
            # ... handler logic ...
"""

import fnmatch
import functools
import logging
import logging.config
import logging.handlers
import os
import random
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar, cast

import structlog
from typing_extensions import override

from protean.domain.context import has_domain_context
from protean.integrations.logging import (
    LOG_RECORD_RESERVED_ATTRS as _RESERVED_LOG_RECORD_ATTRS,
)
from protean.integrations.logging import (
    OTelTraceContextFilter,
    ProteanCorrelationFilter,
    ProteanRedactionFilter,
    make_redaction_processor,
)
from protean.utils.globals import current_domain, g

_T = TypeVar("_T")


# ---------------------------------------------------------------------------
# Environment detection
# ---------------------------------------------------------------------------


def _detect_env() -> str:
    """Detect the runtime environment from standard env vars.

    Returns an empty string when ``PROTEAN_ENV``, ``ENV`` and ``ENVIRONMENT``
    are all unset. An unset environment logs at INFO with the colored console
    renderer; only an explicit ``development`` selects DEBUG.
    """
    return (
        os.getenv("PROTEAN_ENV") or os.getenv("ENV") or os.getenv("ENVIRONMENT") or ""
    ).lower()


_ENV_LEVEL_MAP = {
    "production": "INFO",
    "staging": "INFO",
    "development": "DEBUG",
    "test": "WARNING",
}

# Third-party loggers that are noisy at DEBUG/INFO
_NOISY_LOGGERS = {
    "urllib3": logging.WARNING,
    "asyncio": logging.WARNING,
    "sqlalchemy.engine": logging.WARNING,
    "sqlalchemy.pool": logging.WARNING,
    "elasticsearch": logging.WARNING,
    "redis": logging.WARNING,
}

# Protean framework loggers — reasonable defaults so apps don't have to
# manually suppress framework noise
_FRAMEWORK_LOGGERS_NORMAL = {
    "protean.server.engine": logging.INFO,
    "protean.server.subscription": logging.INFO,
    "protean.server.outbox_processor": logging.INFO,
    "protean.access": logging.INFO,
    "protean.access.http": logging.INFO,
    "protean.perf": logging.WARNING,
    "protean.security": logging.WARNING,
    "protean.snapshot": logging.WARNING,
    "protean.core": logging.WARNING,
    "protean.adapters": logging.WARNING,
    "protean.adapters.database.sqlalchemy.slow_query": logging.WARNING,
}

# The logger name whose events are subject to tail sampling. All other
# loggers pass through both the processor and the filter unmodified.
_ACCESS_LOGGER_NAME = "protean.access"
_ACCESS_LOGGER_PREFIX = _ACCESS_LOGGER_NAME + "."

# Dedicated loggers for the wide event access log and slow-handler detection
access_logger = logging.getLogger(_ACCESS_LOGGER_NAME)
# Sub-logger used by the FastAPI HTTP wide event middleware. Because the
# name is nested under ``protean.access``, tail sampling filters attached to
# the parent logger propagate naturally.
http_access_logger = logging.getLogger(_ACCESS_LOGGER_NAME + ".http")
perf_logger = logging.getLogger("protean.perf")

# ``_RESERVED_LOG_RECORD_ATTRS`` is imported from ``protean.integrations.logging``
# at the top of this module; the re-export keeps the name consistent with
# prior usage while the frozenset lives in a single place.

# Framework-reserved field names that application context cannot overwrite
_FRAMEWORK_FIELDS = frozenset(
    {
        "kind",
        "message_type",
        "message_id",
        "aggregate",
        "aggregate_id",
        "events_raised",
        "events_raised_count",
        "repo_operations",
        "uow_outcome",
        "handler",
        "duration_ms",
        "status",
        "error_type",
        "error_message",
        "correlation_id",
        "causation_id",
    }
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _install_root_filter(filter_: logging.Filter) -> None:
    """Attach ``filter_`` to the root logger and to each of its handlers.

    A logger's filters run only for records logged on that logger, not for
    records that propagate up from child loggers. Handler filters run for
    every record the handler processes, so the filter also goes on each
    handler the root logger holds at call time.

    A target that already holds a filter of the same class is skipped, so
    repeated calls add no duplicates. The check runs per target: a handler
    that lacks the filter still gets it when the root logger already has it.
    """
    root = logging.getLogger()
    filter_cls = type(filter_)
    targets: list[logging.Filterer] = [root, *root.handlers]
    for target in targets:
        if not any(isinstance(f, filter_cls) for f in target.filters):
            target.addFilter(filter_)


def _add_redaction_filter_if_uncovered(
    target: logging.Filterer, filter_: ProteanRedactionFilter
) -> None:
    """Add ``filter_`` to ``target`` unless ``target`` already masks all its keys.

    The keys of every ``ProteanRedactionFilter`` on ``target`` count together,
    so a filter whose keys are split across two existing filters is not added.
    """
    masked: set[str] = set()
    for existing in target.filters:
        if isinstance(existing, ProteanRedactionFilter):
            masked |= existing._keys
    if not filter_._keys <= masked:
        target.addFilter(filter_)


# The filters that write context ids onto log records, and the full set of
# filters Protean attaches to the root logger and its handlers.
_CONTEXT_FILTERS = (ProteanCorrelationFilter, OTelTraceContextFilter)
_PROTEAN_ROOT_FILTERS = (*_CONTEXT_FILTERS, ProteanRedactionFilter)


def _move_redaction_filter_last() -> None:
    """Move each ``ProteanRedactionFilter`` after the last Protean context filter.

    Covers the root logger and each of its handlers. A target changes only
    when a redaction filter sits before a context filter. The redaction
    filters then go right after the last context filter, and every other
    filter keeps its relative order. The target gets a new list holding the
    same filter objects, and the old list is left unchanged.
    """
    # Stdlib runs filters in list order, and the context filters write
    # ``correlation_id``, ``causation_id``, ``trace_id`` and ``span_id`` onto
    # the record. Redaction runs after them, or a configured key among those
    # ids reaches the formatter unmasked.
    root = logging.getLogger()
    targets: list[logging.Filterer] = [root, *root.handlers]
    for target in targets:
        reordered = _filters_with_redaction_last(list(target.filters))
        if reordered is not None:
            # Bind a new list instead of mutating the old one, so a record being
            # filtered on another thread finishes its pass over the old list.
            target.filters = reordered


def _filters_with_redaction_last(filters: list[_T]) -> list[_T] | None:
    """Return *filters* with each ``ProteanRedactionFilter`` moved right after
    the last Protean context filter, or None when no redaction filter sits
    before a context filter."""
    context_positions = [
        i for i, f in enumerate(filters) if isinstance(f, _CONTEXT_FILTERS)
    ]
    if not context_positions:
        return None
    last_context = context_positions[-1]
    if not any(isinstance(f, ProteanRedactionFilter) for f in filters[:last_context]):
        return None
    redaction = [f for f in filters if isinstance(f, ProteanRedactionFilter)]
    head = [
        f
        for f in filters[: last_context + 1]
        if not isinstance(f, ProteanRedactionFilter)
    ]
    tail = [
        f
        for f in filters[last_context + 1 :]
        if not isinstance(f, ProteanRedactionFilter)
    ]
    return [*head, *redaction, *tail]


def configure_logging(
    level: str | None = None,
    format: str = "auto",
    log_dir: str | Path | None = None,
    log_file_prefix: str | None = None,
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
    extra_processors: list[Any] | None = None,
    per_logger: dict[str, str] | None = None,
    dict_config: dict[str, Any] | None = None,
    redact: list[str] | None = None,
) -> None:
    """Configure structured logging for a Protean application.

    When called with no arguments, auto-detects ``PROTEAN_ENV`` and sets up
    environment-appropriate structured logging:

    - **production / staging**: JSON output, INFO level
    - **development**: colored console output with rich tracebacks, DEBUG level
    - **test**: WARNING level, minimal output
    - **unset** (no ``PROTEAN_ENV``, ``ENV`` or ``ENVIRONMENT``): colored
      console output, INFO level

    Args:
        level: Logging level override (``DEBUG``, ``INFO``, ``WARNING``,
            ``ERROR``, ``CRITICAL``). When *None*, determined by environment.
            Can also be overridden via the ``PROTEAN_LOG_LEVEL`` env var.
        format: Output format. ``"json"`` forces JSON, ``"console"`` forces
            colored console, ``"auto"`` (default) picks based on environment.
        log_dir: Directory for rotating log files. *None* disables file
            logging.
        log_file_prefix: Filename prefix for log files (e.g. ``"myapp"``
            produces ``myapp.log`` and ``myapp_error.log``). Defaults to
            ``"protean"`` if not specified.
        max_bytes: Maximum size in bytes before log file rotation. Default 10 MB.
        backup_count: Number of rotated log files to keep. Default 5.
        extra_processors: Optional list of additional structlog processors to
            insert before the renderer (e.g. correlation-context injection).
            The redaction processor runs after them.
        per_logger: Optional mapping of logger names to level strings. Applied
            after global setup so individual loggers can be tuned independently.
            Example: ``{"protean.server.engine": "WARNING", "myapp.orders": "DEBUG"}``.
        dict_config: Optional ``logging.config.dictConfig``-compatible dict.
            When provided, bypasses the environment-aware setup and applies the
            dict directly via ``logging.config.dictConfig()``. The user-supplied
            dict is expected to include any handlers/formatters desired. After
            applying, ``ProteanCorrelationFilter`` is still installed on the
            root logger and its handlers, and so is
            ``ProteanRedactionFilter`` when ``redact`` is given. Protean
            filters the dict declares on the root logger are copied to each
            root handler too.
        redact: Optional list of field names to mask in log output. Values are
            replaced with ``"[REDACTED]"`` on log records (stdlib) and event
            dicts (structlog). Matching is case-insensitive. When ``None``
            (default), redaction is disabled. Opt in by passing an explicit
            list, or configure ``[logging].redact`` in ``domain.toml`` so
            ``Domain.configure_logging()`` forwards it here. On the root
            logger and each root handler, any ``ProteanRedactionFilter``
            (one a ``dict_config`` declared included) is moved after the
            correlation and trace-context filters, so it can mask the ids
            they write.
    """
    # Append the redaction processor so it runs AFTER any caller-supplied
    # processors (correlation, OTel, custom enrichment), guaranteeing that
    # sensitive fields added anywhere upstream are masked before the renderer.
    if redact:
        redaction_proc = make_redaction_processor(redact)
        extra_processors = [*list(extra_processors or []), redaction_proc]

    if dict_config is not None:
        _configure_from_dict(dict_config, redact, extra_processors)
        return

    env = _detect_env()
    numeric_level = _resolve_log_level(level, env)

    # --- stdlib logging setup (with ProcessorFormatter bridge) ---
    _setup_stdlib_logging(
        numeric_level=numeric_level,
        log_dir=Path(log_dir) if log_dir else None,
        log_file_prefix=log_file_prefix or "protean",
        max_bytes=max_bytes,
        backup_count=backup_count,
        env=env,
        format=format,
        extra_processors=extra_processors,
    )

    # --- structlog setup ---
    _setup_structlog(env=env, format=format, extra_processors=extra_processors)

    # --- redaction filter on the root logger and its handlers (stdlib path) ---
    if redact:
        _install_root_filter(ProteanRedactionFilter(redact))
        _move_redaction_filter_last()

    # --- per-logger overrides ---
    if per_logger:
        for logger_name, logger_level in per_logger.items():
            logging.getLogger(logger_name).setLevel(
                getattr(logging, logger_level.upper(), logging.INFO)
            )


def _resolve_log_level(level: str | None, env: str) -> int:
    """Return the numeric log level: *level* if given, else the
    ``PROTEAN_LOG_LEVEL`` env var, else the default for *env*.

    A name that is not an attribute of the ``logging`` module resolves to
    ``logging.INFO``.
    """
    if level is None:
        level = os.getenv("PROTEAN_LOG_LEVEL", _ENV_LEVEL_MAP.get(env, "INFO")).upper()
    else:
        level = level.upper()

    return cast(int, getattr(logging, level, logging.INFO))


def _configure_from_dict(
    dict_config: dict[str, Any],
    redact: list[str] | None,
    extra_processors: list[Any] | None,
) -> None:
    """Apply *dict_config* with ``logging.config.dictConfig``, then set up
    structlog and the Protean filters on the root logger and its handlers."""
    logging.config.dictConfig(dict_config)
    # Set up structlog so that get_logger() calls produce well-formed
    # output even when the user supplies their own stdlib dictConfig.
    env = _detect_env()
    _setup_structlog(env=env, format="auto", extra_processors=extra_processors)
    # Install ProteanCorrelationFilter on the root logger and its handlers
    # so correlation_id and causation_id are available in every log
    # record, matching the behavior of Domain.configure_logging().
    _install_root_filter(ProteanCorrelationFilter())
    if redact:
        _install_root_filter(ProteanRedactionFilter(redact))
    _copy_root_filters_to_handlers()
    _move_redaction_filter_last()


def _copy_root_filters_to_handlers() -> None:
    """Install each Protean filter on the root logger onto each root handler."""
    # Root-logger filters do not run for records from child loggers, so
    # Protean filters the dict declared on the root logger alone also go
    # on each root handler. dictConfig() keeps the root logger's existing
    # filters, so the root can hold several redaction filters with
    # different keys. Each one goes on every handler that does not
    # already mask all its keys: copying only the first of its class
    # would leave the other filters' keys unmasked.
    root = logging.getLogger()
    for filter_ in list(root.filters):
        if isinstance(filter_, ProteanRedactionFilter):
            for handler in root.handlers:
                _add_redaction_filter_if_uncovered(handler, filter_)
        elif isinstance(filter_, _PROTEAN_ROOT_FILTERS):
            _install_root_filter(filter_)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get a configured structlog logger instance.

    Args:
        name: Logger name (typically ``__name__``).

    Returns:
        A structlog ``BoundLogger`` wrapping the stdlib logger.
    """
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


def add_context(**kwargs: Any) -> None:
    """Bind context variables that will appear in all subsequent log messages.

    Uses ``contextvars`` so context propagates correctly across ``await``
    boundaries and thread-local storage.

    Example::

        add_context(request_id="abc-123", customer_id="cust-001")
        logger.info("processing")  # includes request_id and customer_id
    """
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_context() -> None:
    """Clear all bound context variables."""
    structlog.contextvars.clear_contextvars()


def bind_event_context(**kwargs: Any) -> None:
    """Add business-specific fields to the current wide event.

    Call it from handler code to add domain context to the access log, such
    as user tier, order total or feature flags. Multiple calls accumulate,
    and a later call overwrites a key an earlier call set. Outside handler
    code, the keys are still bound to the current structlog context, and
    they are cleared when the next handler invocation starts.

    Inside a FastAPI endpoint running under ``DomainContextMiddleware``, the
    fields also reach the HTTP wide event for that request.
    """
    structlog.contextvars.bind_contextvars(**kwargs)
    # Starlette runs the endpoint in a child task whose ``contextvars`` copy
    # the middleware cannot see, so the fields are also written to the
    # extras dict the middleware set up on ``g`` before ``call_next``.
    extras = _http_wide_event_extras()
    if extras is not None:
        extras.update(kwargs)


def unbind_event_context(*keys: str) -> None:
    """Remove specific fields from the current wide event context."""
    structlog.contextvars.unbind_contextvars(*keys)
    extras = _http_wide_event_extras()
    if extras is not None:
        for key in keys:
            extras.pop(key, None)


def _http_wide_event_extras() -> dict[str, Any] | None:
    """Return the HTTP wide-event extras dict, or ``None`` when absent.

    Only present when ``DomainContextMiddleware`` has initialised it for
    the current request. Any failure to reach ``g`` (no domain context, or a
    proxy lookup that raises) yields ``None`` so callers can treat absence the
    same as "no middleware in play".
    """
    try:
        extras = g.get("_http_wide_event_extras")
    except (AttributeError, RuntimeError):
        return None
    return extras if isinstance(extras, dict) else None


def _reset_access_log_counters() -> None:
    """Reset per-handler access log counters on g.

    Does nothing when no domain context is active.
    """
    if has_domain_context():
        g._access_log_repo_loads = 0
        g._access_log_repo_saves = 0
        g._access_log_events_raised = []
        g._access_log_uow_outcome = "no_uow"


def _get_correlation_context() -> tuple[str, str]:
    """Extract correlation_id and causation_id from the current message context."""
    if not has_domain_context():
        return ("", "")
    msg = g.get("message_in_context")
    if msg is None:
        return ("", "")
    metadata = getattr(msg, "metadata", None)
    domain_meta = getattr(metadata, "domain", None) if metadata else None
    if domain_meta is None:
        return ("", "")
    return (
        domain_meta.correlation_id or "",
        domain_meta.causation_id or "",
    )


def _extract_aggregate_info(item: Any, handler_cls: type) -> tuple[str, str]:
    """Extract aggregate type name and aggregate ID from item or handler class."""
    aggregate = ""
    aggregate_id = ""

    # Get aggregate type from item's meta or handler's meta
    part_of = getattr(getattr(item, "meta_", None), "part_of", None)
    if part_of is None:
        part_of = getattr(getattr(handler_cls, "meta_", None), "part_of", None)

    if part_of is not None:
        aggregate = part_of.__name__
        aggregate_id = _aggregate_id_from_stream(item, part_of)

    return aggregate, aggregate_id


def _aggregate_id_from_stream(item: Any, part_of: type) -> str:
    """Return the aggregate ID in the stream name of *item*'s message
    metadata, or ``""`` when the stream does not belong to *part_of*."""
    metadata = getattr(item, "_metadata", None)
    headers = getattr(metadata, "headers", None) if metadata is not None else None
    if headers is None:
        return ""
    stream = getattr(headers, "stream", None) or ""
    stream_category = getattr(getattr(part_of, "meta_", None), "stream_category", "")
    if not (stream and stream_category):
        return ""
    cmd_prefix = f"{stream_category}:command-"
    evt_prefix = f"{stream_category}-"
    if cmd_prefix in stream:
        return stream.split(cmd_prefix, 1)[1]
    if stream.startswith(evt_prefix):
        return stream[len(evt_prefix) :]
    return ""


def _read_access_log_counters() -> tuple[list[str], dict[str, int], str]:
    """Read per-handler access log counters from g.

    Returns:
        Tuple of (events_raised, repo_operations, uow_outcome)
    """
    # ``g`` raises ``AttributeError`` outside a domain context, so the
    # ``getattr`` defaults also cover that case.
    events_raised = getattr(g, "_access_log_events_raised", []) or []
    repo_loads = getattr(g, "_access_log_repo_loads", 0) or 0
    repo_saves = getattr(g, "_access_log_repo_saves", 0) or 0
    uow_outcome = getattr(g, "_access_log_uow_outcome", "no_uow") or "no_uow"
    return (
        list(events_raised),
        {"loads": repo_loads, "saves": repo_saves},
        uow_outcome,
    )


def get_logging_config_value(key: str, default: _T) -> _T:
    """Read a single value from the domain's ``[logging]`` config section.

    Returns ``default`` when no domain is bound to the current context or when
    the key is absent. Uses ``has_domain_context()`` to avoid triggering the
    outside-domain-context warning that ``current_domain`` would emit outside a
    domain context. A ``[logging]`` value that is not a table also yields
    ``default``, silently, because callers sit on a hot path (e.g. per-query
    instrumentation).
    """
    if not has_domain_context():
        return default
    section = current_domain.config.get("logging", {})
    if not isinstance(section, dict):
        return default
    return cast(_T, section.get(key, default))


def _get_slow_handler_threshold() -> float:
    """Read slow_handler_threshold_ms from domain config. Returns 0 to disable."""
    return float(get_logging_config_value("slow_handler_threshold_ms", 500))


# ---------------------------------------------------------------------------
# Tail sampling for wide events
# ---------------------------------------------------------------------------

#: Level-name strings that mean "ERROR or above". ``structlog.stdlib.add_log_level``
#: maps ``.exception()`` to ``"error"`` and ``.critical()`` to ``"critical"``,
#: but ``.fatal()`` yields ``"fatal"`` unchanged — so we include it explicitly
#: to match the documented ``level >= ERROR`` semantics.
_ERROR_LEVEL_NAMES: frozenset[str] = frozenset({"error", "critical", "fatal"})


def _match_critical_stream(message_type: str, patterns: Iterable[str]) -> bool:
    """Return True when ``message_type`` matches any pattern in ``patterns``.

    Patterns are ``fnmatch`` globs (``"Payment*"``, ``"Auth*"``). Matching is
    case-sensitive so operators can target specific message types without
    fear of accidental matches from case-folded lookalikes.
    """
    if not message_type:
        return False
    return any(fnmatch.fnmatchcase(message_type, pattern) for pattern in patterns)


class TailSamplingProcessor:
    """Structlog processor that samples wide events from ``protean.access``.

    Events from any other logger pass through unchanged, and so does an
    event that already carries ``sampling_decision``. For other events on
    the ``protean.access`` logger, it applies the rules below and either adds
    sampling metadata (``sampling_decision``, ``sampling_rule``,
    ``sampling_rate``) to the event dict or raises
    :class:`structlog.DropEvent` to drop it.

    Rules (in order, first match wins):

    1. Errors are kept: ``status == "failed"`` or log level >= ``ERROR``.
    2. Slow requests are kept: ``status == "slow"``.
    3. Critical streams are kept: ``message_type`` matches any
       ``critical_streams`` glob pattern.
    4. Anything else is kept at ``default_rate``.

    This processor covers direct ``structlog.get_logger("protean.access")``
    call sites. Use :class:`TailSamplingFilter` for stdlib records, which
    is the path most Protean wide events take.
    """

    def __init__(
        self,
        default_rate: float = 0.05,
        always_keep_errors: bool = True,
        always_keep_slow: bool = True,
        critical_streams: Iterable[str] | None = None,
    ) -> None:
        self.default_rate = float(default_rate)
        self.always_keep_errors = bool(always_keep_errors)
        self.always_keep_slow = bool(always_keep_slow)
        self.critical_streams: tuple[str, ...] = tuple(critical_streams or ())

    def __call__(
        self, logger: Any, method: str, event_dict: dict[str, Any]
    ) -> dict[str, Any]:
        logger_name = event_dict.get("logger", "") or ""
        if logger_name != _ACCESS_LOGGER_NAME and not logger_name.startswith(
            _ACCESS_LOGGER_PREFIX
        ):
            return event_dict

        # When a stdlib record is rendered through ``ProcessorFormatter``'s
        # ``foreign_pre_chain``, the ``TailSamplingFilter`` has already made
        # the keep/drop decision and annotated the record. Re-sampling here
        # would draw ``random()`` twice and could override the filter's
        # ``kept`` decision with a drop. Short-circuit when the metadata
        # is already present — the filter's decision is authoritative.
        if "sampling_decision" in event_dict:
            return event_dict

        status = event_dict.get("status")
        level = str(event_dict.get("level", "")).lower()

        if self.always_keep_errors and (
            status == "failed" or level in _ERROR_LEVEL_NAMES
        ):
            return _kept(event_dict, "error", 1.0)

        if self.always_keep_slow and status == "slow":
            return _kept(event_dict, "slow", 1.0)

        if self.critical_streams:
            message_type = event_dict.get("message_type") or ""
            if _match_critical_stream(message_type, self.critical_streams):
                return _kept(event_dict, "critical_stream", 1.0)

        if random.random() < self.default_rate:
            return _kept(event_dict, "random", self.default_rate)

        raise structlog.DropEvent


def _kept(event_dict: dict[str, Any], rule: str, rate: float) -> dict[str, Any]:
    """Annotate ``event_dict`` with sampling metadata and return it."""
    event_dict["sampling_decision"] = "kept"
    event_dict["sampling_rule"] = rule
    event_dict["sampling_rate"] = rate
    return event_dict


class TailSamplingFilter(logging.Filter):
    """Stdlib logging filter that samples wide events from ``protean.access``.

    Mirrors :class:`TailSamplingProcessor` for stdlib records. The filter is
    attached to the ``protean.access`` logger so it runs before any handler
    sees the record. Records outside the ``protean.access`` namespace are
    never dropped and are not annotated with sampling metadata.

    When a record is kept, ``sampling_decision``, ``sampling_rule``, and
    ``sampling_rate`` are set on the record so they flow through
    ``ProcessorFormatter`` / ``ExtraAdder`` into the rendered output. When
    dropped, :meth:`filter` returns ``False`` and the record never reaches a
    handler.
    """

    def __init__(
        self,
        default_rate: float = 0.05,
        always_keep_errors: bool = True,
        always_keep_slow: bool = True,
        critical_streams: Iterable[str] | None = None,
    ) -> None:
        super().__init__()
        self.default_rate = float(default_rate)
        self.always_keep_errors = bool(always_keep_errors)
        self.always_keep_slow = bool(always_keep_slow)
        self.critical_streams: tuple[str, ...] = tuple(critical_streams or ())

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        name = record.name
        if name != _ACCESS_LOGGER_NAME and not name.startswith(_ACCESS_LOGGER_PREFIX):
            return True

        status = getattr(record, "status", None)

        if self.always_keep_errors and (
            status == "failed" or record.levelno >= logging.ERROR
        ):
            _annotate_record(record, "error", 1.0)
            return True

        if self.always_keep_slow and status == "slow":
            _annotate_record(record, "slow", 1.0)
            return True

        if self.critical_streams:
            message_type = getattr(record, "message_type", None) or ""
            if _match_critical_stream(message_type, self.critical_streams):
                _annotate_record(record, "critical_stream", 1.0)
                return True

        if random.random() < self.default_rate:
            _annotate_record(record, "random", self.default_rate)
            return True

        return False


def _annotate_record(record: logging.LogRecord, rule: str, rate: float) -> None:
    """Set sampling metadata attributes on a stdlib ``LogRecord``."""
    record.sampling_decision = "kept"
    record.sampling_rule = rule
    record.sampling_rate = rate


@contextmanager
def access_log_handler(
    kind: str, item: Any, handler_cls: type, handler_method_name: str
) -> Iterator[None]:
    """Context manager that measures handler duration and emits a wide event.

    Saves the current structlog contextvars at entry (so outer context such as
    per-request bindings from ``add_context()`` is preserved), resets them for
    a clean handler scope, collects framework + app context, emits a single
    wide event on exit, and restores the previous contextvars.

    Args:
        kind: Handler kind — "command", "event", "query", or "projector".
        item: The domain object being handled (command, event, or query).
        handler_cls: The handler class dispatching the item.
        handler_method_name: The name of the specific handler method.
    """
    # Snapshot and clear outer context so each handler starts clean
    saved_context = structlog.contextvars.get_contextvars()
    structlog.contextvars.clear_contextvars()
    _reset_access_log_counters()

    started_at = time.perf_counter()
    error_info: Exception | None = None
    try:
        yield
    except Exception as exc:  # keeps the error for the wide event, then re-raises
        error_info = exc
        raise
    finally:
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)

        # Collect application-provided context (via bind_event_context)
        app_context = structlog.contextvars.get_contextvars()

        # Restore the outer context that was active before this handler
        structlog.contextvars.clear_contextvars()
        if saved_context:
            structlog.contextvars.bind_contextvars(**saved_context)

        # Build and emit the wide event inside a try/except so that
        # emission failures never mask the original handler exception
        # or break otherwise-successful handling.
        try:
            _emit_wide_event(
                kind,
                item,
                handler_cls,
                handler_method_name,
                duration_ms,
                error_info,
                app_context,
            )
        except Exception:
            # Last-resort: log that the access log itself failed, but
            # never let this propagate.
            logging.getLogger(__name__).debug(
                "access_log_emission_failed", exc_info=True
            )


def _emit_wide_event(
    kind: str,
    item: Any,
    handler_cls: type,
    handler_method_name: str,
    duration_ms: float,
    error_info: Exception | None,
    app_context: dict[str, Any],
) -> None:
    """Build and emit the wide event log entry.

    Extracted from ``access_log_handler`` so that emission failures can be
    caught without interfering with handler exception propagation.
    """
    message_type_name, message_id = _message_type_and_id(item)
    aggregate, aggregate_id = _extract_aggregate_info(item, handler_cls)
    correlation_id, causation_id = _get_correlation_context()
    events_raised, repo_operations, uow_outcome = _read_access_log_counters()

    handler_name = f"{handler_cls.__name__}.{handler_method_name}"
    status = _handler_status(error_info, duration_ms)

    # Build the wide event — strip keys that collide with framework-reserved
    # names or stdlib LogRecord attributes to prevent KeyError / overwrites.
    forbidden_keys = _FRAMEWORK_FIELDS | _RESERVED_LOG_RECORD_ATTRS
    wide_event = {k: v for k, v in app_context.items() if k not in forbidden_keys}
    wide_event.update(
        {
            "kind": kind,
            "message_type": message_type_name,
            "message_id": str(message_id),
            "aggregate": aggregate,
            "aggregate_id": str(aggregate_id),
            "events_raised": events_raised,
            "events_raised_count": len(events_raised),
            "repo_operations": repo_operations,
            "uow_outcome": uow_outcome,
            "handler": handler_name,
            "duration_ms": duration_ms,
            "status": status,
            "error_type": type(error_info).__name__ if error_info else None,
            "error_message": (str(error_info)[:256] if error_info else None),
            "correlation_id": correlation_id,
            "causation_id": causation_id,
        }
    )

    _log_wide_event(status, error_info, wide_event)


def _message_type_and_id(item: Any) -> tuple[Any, Any]:
    """Return the message type name of *item* and the message id in its
    metadata headers, or ``"unknown"`` and ``""`` when they are absent."""
    message_type = getattr(item, "__class__", None)
    message_type_name = (
        getattr(message_type, "__type__", None)
        or getattr(message_type, "__name__", "unknown")
        if message_type
        else "unknown"
    )
    message_id = ""
    metadata = getattr(item, "_metadata", None)
    headers = getattr(metadata, "headers", None) if metadata is not None else None
    if headers is not None:
        message_id = getattr(headers, "id", "") or ""
    return message_type_name, message_id


def _handler_status(error_info: Exception | None, duration_ms: float) -> str:
    """Return ``"failed"`` when the handler raised, ``"slow"`` when it ran
    past the slow-handler threshold, and ``"ok"`` otherwise."""
    if error_info is not None:
        return "failed"
    threshold = _get_slow_handler_threshold()
    return "slow" if (threshold > 0 and duration_ms > threshold) else "ok"


def _log_wide_event(
    status: str, error_info: Exception | None, wide_event: dict[str, Any]
) -> None:
    """Log *wide_event* on the access logger at the level *status* calls for,
    and on the perf logger too when the handler was slow."""
    if error_info is not None:
        access_logger.error(
            "access.handler_failed",
            extra=wide_event,
            exc_info=(
                type(error_info),
                error_info,
                error_info.__traceback__,
            ),
        )
    elif status == "slow":
        access_logger.warning("access.handler_completed", extra=wide_event)
        # Separate perf logger for routing slow-handler alerts independently
        perf_logger.warning("slow_handler", extra=wide_event)
    else:
        access_logger.info("access.handler_completed", extra=wide_event)


def log_method_call(func: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator that logs method entry, exit, and exceptions.

    Useful for tracing command and event handler execution::

        @log_method_call
        def handle(self, command):
            ...

    Logs at DEBUG level, so only visible when ``level="DEBUG"``.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        logger = get_logger(func.__module__)

        logger.debug(
            "method_call_start",
            method=func.__name__,
            args=args[1:] if args else [],  # Skip self
            kwargs=kwargs,
        )

        try:
            result = func(*args, **kwargs)
            logger.debug(
                "method_call_end",
                method=func.__name__,
                result=result,
            )
            return result
        # Logs the failed call with the traceback, then re-raises.
        except Exception as e:
            logger.exception(
                "method_call_error",
                method=func.__name__,
                error=str(e),
            )
            raise

    return wrapper


def configure_for_testing() -> None:
    """Minimize logging noise in test runs.

    Sets root logger to WARNING and removes any file handlers. Call this
    from a test fixture (e.g. ``conftest.py``)::

        from protean.utils.logging import configure_for_testing
        configure_for_testing()
    """
    root = logging.getLogger()
    root.setLevel(logging.WARNING)

    for handler in root.handlers[:]:
        if isinstance(handler, logging.FileHandler):
            root.removeHandler(handler)


# ---------------------------------------------------------------------------
# Internal setup
# ---------------------------------------------------------------------------


def _build_shared_processors(
    extra_processors: list[Any] | None = None,
) -> list[Any]:
    """Build the shared processor chain used by both stdlib and structlog paths.

    This chain runs on every log event — whether it originated from a stdlib
    ``logging.getLogger()`` call or a structlog ``get_logger()`` call — before
    the final renderer produces output.
    """
    processors: list[Any] = [
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.stdlib.ExtraAdder(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.contextvars.merge_contextvars,
    ]
    if extra_processors:
        processors.extend(extra_processors)
    return processors


def _build_renderer(env: str, format: str) -> Any:
    """Build the final renderer (JSON or console) based on environment."""
    use_json = format == "json" or (
        format == "auto" and env in ("production", "staging")
    )
    if use_json:
        return structlog.processors.JSONRenderer()
    return structlog.dev.ConsoleRenderer(
        colors=True,
        exception_formatter=structlog.dev.RichTracebackFormatter(
            show_locals=True,
            max_frames=2,
        ),
    )


def _build_processor_formatter(
    env: str,
    format: str,
    shared_processors: list[Any],
) -> structlog.stdlib.ProcessorFormatter:
    """Build a ``ProcessorFormatter`` that handles final rendering.

    Both stdlib ``LogRecord`` objects (via ``foreign_pre_chain``) and structlog
    events (pre-processed by structlog's chain ending in ``wrap_for_formatter``)
    converge here for a single rendering pass.  This avoids double-encoding.
    """
    return structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            _build_renderer(env, format),
        ],
        foreign_pre_chain=shared_processors,
    )


def _setup_stdlib_logging(
    numeric_level: int,
    log_dir: Path | None,
    log_file_prefix: str,
    max_bytes: int,
    backup_count: int,
    env: str = "development",
    format: str = "auto",
    extra_processors: list[Any] | None = None,
) -> None:
    """Configure stdlib logging with ``ProcessorFormatter`` bridge.

    Every stdlib handler is given a ``structlog.stdlib.ProcessorFormatter``
    so that ``logging.getLogger()`` records flow through the same processor
    chain as ``get_logger()`` events.  This guarantees uniform output shape
    (JSON in production, colored console in development) regardless of
    whether the call site uses stdlib or structlog.
    """
    root = logging.getLogger()
    root.setLevel(numeric_level)

    # Remove existing handlers to avoid duplicates on re-configuration
    root.handlers = []

    shared_processors = _build_shared_processors(extra_processors)
    formatter = _build_processor_formatter(env, format, shared_processors)

    # Console handler (always present). Logs go to stderr so they never corrupt
    # machine-readable output written to stdout by CLI commands (e.g. the JSON
    # from `protean ir show` / `protean schema generate`). Container runtimes and
    # orchestrators capture stderr alongside stdout, so server log collection is
    # unaffected.
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(numeric_level)
    console.setFormatter(formatter)
    root.addHandler(console)

    # Rotating file handlers (opt-in)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)

        main_file = logging.handlers.RotatingFileHandler(
            filename=log_dir / f"{log_file_prefix}.log",
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        main_file.setLevel(numeric_level)
        main_file.setFormatter(formatter)
        root.addHandler(main_file)

        error_file = logging.handlers.RotatingFileHandler(
            filename=log_dir / f"{log_file_prefix}_error.log",
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        error_file.setLevel(logging.ERROR)
        error_file.setFormatter(formatter)
        root.addHandler(error_file)

    # Suppress noisy third-party loggers
    for logger_name, logger_level in _NOISY_LOGGERS.items():
        logging.getLogger(logger_name).setLevel(logger_level)

    # Set Protean framework loggers to sensible levels. Each branch clears the
    # levels the other one sets, so reconfiguring between DEBUG and a quieter
    # level does not keep the previous call's framework levels.
    if numeric_level == logging.DEBUG:
        for logger_name in _FRAMEWORK_LOGGERS_NORMAL:
            logging.getLogger(logger_name).setLevel(logging.NOTSET)
        logging.getLogger("protean").setLevel(logging.DEBUG)
    else:
        logging.getLogger("protean").setLevel(logging.NOTSET)
        for logger_name, logger_level in _FRAMEWORK_LOGGERS_NORMAL.items():
            logging.getLogger(logger_name).setLevel(logger_level)


def _setup_structlog(
    env: str,
    format: str,
    extra_processors: list[Any] | None = None,
) -> None:
    """Configure structlog processors and renderer.

    The structlog chain retains its own renderer so that events logged via
    ``get_logger()`` produce a fully rendered string *before* hitting the
    stdlib handler.  This is compatible with pytest's ``caplog`` and any
    handler that does not use ``ProcessorFormatter``.

    Stdlib loggers (``logging.getLogger()``) take a separate path through
    the ``ProcessorFormatter`` on each handler — see ``_setup_stdlib_logging``.
    """
    processors: list[Any] = [
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.contextvars.merge_contextvars,
        structlog.processors.CallsiteParameterAdder(
            parameters=[
                structlog.processors.CallsiteParameter.FILENAME,
                structlog.processors.CallsiteParameter.LINENO,
                structlog.processors.CallsiteParameter.FUNC_NAME,
            ]
        ),
    ]

    if extra_processors:
        processors.extend(extra_processors)

    # Choose renderer
    use_json = format == "json" or (
        format == "auto" and env in ("production", "staging")
    )

    if use_json:
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(
            structlog.dev.ConsoleRenderer(
                colors=True,
                exception_formatter=structlog.dev.RichTracebackFormatter(
                    show_locals=True,
                    max_frames=2,
                ),
            )
        )

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
