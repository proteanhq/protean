"""Structured logging for Protean applications, built on structlog."""

import copy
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
from contextvars import ContextVar
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast, override

import structlog

from protean.domain.context import has_domain_context
from protean.integrations.logging import (
    LOG_RECORD_RESERVED_ATTRS as _RESERVED_LOG_RECORD_ATTRS,
)
from protean.integrations.logging import (
    OTelTraceContextFilter,
    ProteanCorrelationFilter,
    ProteanRedactionFilter,
    make_redaction_processor,
    protean_correlation_processor,
)
from protean.utils.globals import current_domain, g

if TYPE_CHECKING:
    from protean.domain import Domain


def _detect_env() -> str:
    return (
        os.getenv("PROTEAN_ENV") or os.getenv("ENV") or os.getenv("ENVIRONMENT") or ""
    ).lower()


_ENV_LEVEL_MAP = {
    "production": "INFO",
    "staging": "INFO",
    "development": "DEBUG",
    "test": "WARNING",
}

# Third-party loggers that log too much at DEBUG and INFO.
_NOISY_LOGGERS = {
    "urllib3": logging.WARNING,
    "asyncio": logging.WARNING,
    "sqlalchemy.engine": logging.WARNING,
    "sqlalchemy.pool": logging.WARNING,
    "elasticsearch": logging.WARNING,
    "redis": logging.WARNING,
}

# Default levels for Protean loggers, so an app need not quiet the framework itself.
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

# Tail sampling applies to the events of this logger. All other loggers pass through
# the processor and the filter unchanged.
_ACCESS_LOGGER_NAME = "protean.access"
_ACCESS_LOGGER_PREFIX = _ACCESS_LOGGER_NAME + "."

access_logger = logging.getLogger(_ACCESS_LOGGER_NAME)
# The FastAPI middleware logs its HTTP wide events here. Python does not run a
# parent logger's filters for a child's records, so ``Domain.configure_logging``
# attaches the sampling filter to this logger too.
http_access_logger = logging.getLogger(_ACCESS_LOGGER_NAME + ".http")
perf_logger = logging.getLogger("protean.perf")

# Application context cannot overwrite these wide event fields.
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


def _install_root_filter(filter_: logging.Filter) -> None:
    """Attach ``filter_`` to the root logger and to each handler it holds at call time.

    A logger's filters run only for records logged on that logger, and never for
    records that propagate up from child loggers. A handler's filters run for every
    record the handler processes.

    The function skips a target that already holds a filter of the same class, so
    repeated calls add no duplicates. The check runs per target: a handler that lacks
    the filter still gets it when the root logger already has it.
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

    The keys of every ``ProteanRedactionFilter`` on ``target`` count together, so a
    filter whose keys are split across two existing filters is not added.
    """
    masked: set[str] = set()
    for existing in target.filters:
        if isinstance(existing, ProteanRedactionFilter):
            masked |= existing._keys
    if not filter_._keys <= masked:
        target.addFilter(filter_)


# The first tuple holds the filters that write context ids onto log records. The
# second holds every filter Protean attaches to the root logger and its handlers.
_CONTEXT_FILTERS = (ProteanCorrelationFilter, OTelTraceContextFilter)
_PROTEAN_ROOT_FILTERS = (*_CONTEXT_FILTERS, ProteanRedactionFilter)


def _move_redaction_filter_last() -> None:
    """Move each ``ProteanRedactionFilter`` after the last Protean context filter.

    Covers the root logger and each of its handlers. A target changes only when a
    redaction filter sits before a context filter. The redaction filters then go right
    after the last context filter, and every other filter keeps its relative order.
    The target gets a new list holding the same filter objects, and the old list is
    left unchanged.
    """
    # Stdlib runs filters in list order. The context filters write
    # ``correlation_id``, ``causation_id``, ``trace_id`` and ``span_id`` onto the
    # record. Redaction must run after them, or a configured key among those ids
    # reaches the formatter unmasked.
    root = logging.getLogger()
    targets: list[logging.Filterer] = [root, *root.handlers]
    for target in targets:
        reordered = _filters_with_redaction_last(list(target.filters))
        if reordered is not None:
            # Bind a new list instead of mutating the old one, so a record being
            # filtered on another thread finishes its pass over the old list.
            target.filters = reordered


def _filters_with_redaction_last[T](filters: list[T]) -> list[T] | None:
    """Return *filters* with each ``ProteanRedactionFilter`` after the context filters.

    The function places the redaction filters right after the last Protean context
    filter. Returns
    ``None`` when no redaction filter sits before a context filter.
    """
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

    With no arguments, the environment from ``PROTEAN_ENV``, ``ENV`` or
    ``ENVIRONMENT`` sets the output:

    - **production / staging**: JSON output, INFO level
    - **development**: colored console output with rich tracebacks, DEBUG level
    - **test**: WARNING level, minimal output
    - **unset**: colored console output, INFO level

    Args:
        level: Level name (``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``,
            ``CRITICAL``). When ``None``, Protean reads ``PROTEAN_LOG_LEVEL`` and
            then the environment.
        format: ``"json"`` forces JSON, ``"console"`` forces the colored console,
            and ``"auto"`` picks by environment.
        log_dir: Directory for rotating log files. ``None`` disables file logging.
        log_file_prefix: Filename prefix for log files. ``"myapp"`` gives
            ``myapp.log`` and ``myapp_error.log``. ``None`` means ``"protean"``.
        max_bytes: Size in bytes at which a log file rotates.
        backup_count: Number of rotated log files to keep.
        extra_processors: Structlog processors to insert before
            ``ProcessorFormatter.wrap_for_formatter``, such as correlation-context
            injection. The redaction processor runs after
            them.
        per_logger: Level names by logger name, such as
            ``{"protean.server.engine": "WARNING", "myapp.orders": "DEBUG"}``.
            Protean applies them after the global setup.
        dict_config: A ``logging.config.dictConfig`` dict. When given, Protean
            skips the environment setup and applies the dict. Protean expects the
            dict to include the handlers and formatters. ``ProteanCorrelationFilter``
            still goes on the root logger and its handlers, and so does
            ``ProteanRedactionFilter`` when ``redact`` is given. Protean copies each
            Protean filter that the dict declares on the root logger to each root
            handler.
        redact: Field names to mask in log output, matched case-insensitively.
            Their values become ``"[REDACTED]"`` on stdlib log records and on
            structlog event dicts. Every list, an empty one included, also masks
            ``protean.integrations.logging.DEFAULT_REDACT_KEYS``. ``None`` adds no
            redaction. ``Domain.configure_logging()`` passes ``[logging].redact``
            here. Protean moves every ``ProteanRedactionFilter`` on the root logger
            and its handlers after the correlation and trace-context filters, so it
            can mask the ids they write. This includes a filter that a
            ``dict_config`` declares.
    """
    # The redaction processor goes after the caller's processors. It then masks a
    # sensitive field that any of them adds.
    if redact is not None:
        redaction_proc = make_redaction_processor(redact)
        extra_processors = [*list(extra_processors or []), redaction_proc]

    if dict_config is not None:
        _configure_from_dict(dict_config, redact, extra_processors)
        return

    env = _detect_env()
    numeric_level = _resolve_log_level(level, env)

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

    _setup_structlog(extra_processors=extra_processors)

    if redact is not None:
        _install_root_filter(ProteanRedactionFilter(redact))
        _move_redaction_filter_last()

    if per_logger:
        for logger_name, logger_level in per_logger.items():
            logging.getLogger(logger_name).setLevel(
                getattr(logging, logger_level.upper(), logging.INFO)
            )


def _resolve_log_level(level: str | None, env: str) -> int:
    """Return the numeric level of *level*, else ``PROTEAN_LOG_LEVEL``, else *env*.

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
    logging.config.dictConfig(dict_config)
    _keep_event_dicts_on_declared_queue_handlers(dict_config)
    # A stdlib dictConfig leaves structlog unset, and get_logger() would print to
    # stdout past the dict's handlers. ProcessorFormatter skips foreign_pre_chain
    # for a get_logger() event, so the correlation ids that the filter below writes
    # on the record never reach it: the structlog chain adds them instead.
    extra_processors = list(extra_processors or [])
    if protean_correlation_processor not in extra_processors:
        extra_processors.insert(0, protean_correlation_processor)
    _setup_structlog(extra_processors=extra_processors)
    # Every log record carries correlation_id and causation_id, as under
    # Domain.configure_logging().
    _install_root_filter(ProteanCorrelationFilter())
    if redact is not None:
        _install_root_filter(ProteanRedactionFilter(redact))
    _copy_root_filters_to_handlers()
    _move_redaction_filter_last()


def _copy_root_filters_to_handlers() -> None:
    """Install each Protean filter on the root logger onto each root handler."""
    # Root-logger filters do not run for records from child loggers, so Protean
    # filters the dict declared on the root logger alone also go on each root
    # handler. dictConfig() keeps the root logger's existing filters, so the root can
    # hold several redaction filters with different keys. Each one goes on every
    # handler that does not already mask all its keys: copying only the first of its
    # class would leave the other filters' keys unmasked.
    root = logging.getLogger()
    for filter_ in list(root.filters):
        if isinstance(filter_, ProteanRedactionFilter):
            for handler in root.handlers:
                _add_redaction_filter_if_uncovered(handler, filter_)
        elif isinstance(filter_, _PROTEAN_ROOT_FILTERS):
            _install_root_filter(filter_)


def _keep_event_dicts_on_declared_queue_handlers(dict_config: dict[str, Any]) -> None:
    """Queue event dicts from the stock ``QueueHandler``s that ``dict_config`` names.

    A redaction filter behind the queue can then mask a ``get_logger()`` event by
    key. A handler that has its own ``prepare()`` or ``format()`` is left alone, and
    one with a formatter still queues the formatted text.
    """
    # DictConfigurator resolves a "cfg://" reference in place of the handlers section.
    # The registry alone is too wide: an incremental call leaves in it the handlers
    # that code created and named.
    declared = logging.config.DictConfigurator(dict_config).config.get("handlers", {})
    for name in declared:
        handler = logging.getHandlerByName(name)
        if isinstance(handler, logging.handlers.QueueHandler) and _has_stock_prepare(
            handler
        ):
            setattr(
                handler,
                "prepare",
                functools.partial(_prepare_for_queue, handler, handler.prepare),
            )


def _has_stock_prepare(handler: logging.handlers.QueueHandler) -> bool:
    # The stock prepare() calls format(), so an own format() can mask or rewrite
    # the text that prepare() queues.
    stock = logging.handlers.QueueHandler
    return (
        getattr(handler.prepare, "__func__", None) is stock.prepare
        and getattr(handler.format, "__func__", None) is stock.format
    )


def _prepare_for_queue(
    handler: logging.handlers.QueueHandler,
    stock_prepare: Callable[[logging.LogRecord], Any],
    record: logging.LogRecord,
) -> Any:
    # Checked per record because setFormatter() can run after configure_logging().
    if handler.formatter is None:
        event_record = _queueable_event_record(record)
        if event_record is not None:
            return event_record
    return stock_prepare(record)


def _queueable_event_record(record: logging.LogRecord) -> logging.LogRecord | None:
    """Return a copy of a ``get_logger()`` record for a queue to carry.

    The copy keeps the event dict in ``msg``, rebuilt from builtin types so that
    the dict can cross a process queue. Any other record gives ``None``.
    """
    # wrap_for_formatter sets _logger and _name, and leaves the event dict in
    # msg. The stock prepare() would format msg to a string and keep those
    # attributes, and ProcessorFormatter would then call .copy() on the string.
    event_dict = record.msg
    if not (
        hasattr(record, "_logger")
        and hasattr(record, "_name")
        and isinstance(event_dict, dict)
        and not record.args
    ):
        return None
    record = copy.copy(record)
    record.msg = _transport_safe_event(event_dict)
    # A formatter that ran before the queue handler left the unmasked event text here.
    vars(record).pop("message", None)
    record.args = None
    record.exc_info = None
    record.exc_text = None
    record.stack_info = None
    return record


# Deep enough for the nested values a log call carries. The event dict is at depth 0.
_TRANSPORT_MAX_DEPTH = 10

# Values of these types unpickle in any process. Each converter also turns a
# subclass, such as a str Enum from a domain module, into the base type, the
# way ``json.dumps`` writes it. bool comes before int because bool subclasses int.
_TRANSPORT_LEAF_TYPES: tuple[tuple[type, Any], ...] = (
    (bool, bool),
    (str, str.__str__),
    (int, int.__int__),
    (float, float.__float__),
    (bytes, bytes.__bytes__),
)


def _transport_safe_event(event_dict: dict[Any, Any]) -> dict[Any, Any]:
    """Return *event_dict* built only from types that any process can unpickle.

    A ``dict``, ``list`` or ``tuple`` above ``_TRANSPORT_MAX_DEPTH`` keeps its
    structure, and one at that depth becomes its ``repr()``. ``None`` and a ``str``,
    ``int``, ``float``, ``bool`` or ``bytes`` leaf stays a value of that builtin
    type. Any other leaf becomes its ``repr()``, and so does a key that JSON cannot
    hold.

    A field that holds a reference cycle writes each non-empty container once. A
    repeat, or a non-empty container at the depth limit, becomes ``{...}``,
    ``[...]`` or ``(...)``.
    """
    # The process that logs can import a class that the reading process cannot,
    # such as one from a path that domain discovery added to a worker's sys.path.
    # The reader would then fail to unpickle the record and lose the event.
    return {
        _transport_safe_key(key): _transport_safe(
            item, 1, set() if _has_cycle(item) else None
        )
        for key, item in list(event_dict.items())
    }


def _transport_safe(value: Any, depth: int, written: set[int] | None) -> Any:
    """Return *value* as ``_transport_safe_event`` describes.

    *written* holds the ids of the containers already copied from a field that has
    a reference cycle, and is ``None`` for any other field.
    """
    if isinstance(value, (dict, list, tuple)):
        return _transport_safe_container(value, depth, written)
    if value is None:
        return None
    for leaf_type, convert in _TRANSPORT_LEAF_TYPES:
        if isinstance(value, leaf_type):
            return convert(value)
    return _safe_repr(value)


def _transport_safe_container(
    value: dict[Any, Any] | list[Any] | tuple[Any, ...],
    depth: int,
    written: set[int] | None,
) -> Any:
    at_limit = depth >= _TRANSPORT_MAX_DEPTH
    # Following every path through a cycle, here or in repr(), takes time that
    # grows exponentially with the number of links.
    if written is not None and value:
        if at_limit or id(value) in written:
            return _cycle_marker(value)
        written.add(id(value))
    if at_limit:
        return _safe_repr(value)
    if isinstance(value, dict):
        # A list first, because another thread can change the dict during the copy.
        return {
            _transport_safe_key(key): _transport_safe(item, depth + 1, written)
            for key, item in list(value.items())
        }
    items = [_transport_safe(item, depth + 1, written) for item in value]
    return items if isinstance(value, list) else tuple(items)


def _transport_safe_key(key: Any) -> Any:
    # json.dumps raises TypeError for a key of any other type, bytes included.
    if key is None or isinstance(key, (str, int, float)):
        return _transport_safe(key, 0, None)
    return _safe_repr(key)


def _cycle_marker(value: dict[Any, Any] | list[Any] | tuple[Any, ...]) -> str:
    # The text that repr() writes for a container inside itself.
    if isinstance(value, dict):
        return "{...}"
    return "[...]" if isinstance(value, list) else "(...)"


def _has_cycle(value: Any) -> bool:
    """Return whether the containers reachable from *value* form a reference cycle."""
    links: dict[int, list[int]] = {}
    pending = [value]
    while pending:
        container = pending.pop()
        if id(container) in links or not isinstance(container, (dict, list, tuple)):
            continue
        items = list(container.values() if isinstance(container, dict) else container)
        children = [item for item in items if isinstance(item, (dict, list, tuple))]
        links[id(container)] = [id(child) for child in children]
        pending.extend(children)
    try:
        TopologicalSorter(links).prepare()
    except CycleError:
        return True
    return False


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # noqa: BLE001 - a user __repr__ can raise any type
        return f"<unrepresentable {type(value).__qualname__}>"


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structlog ``BoundLogger`` that wraps the stdlib logger *name*."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


def add_context(**kwargs: Any) -> None:
    """Bind context variables that appear in every later log message.

    The context lives in ``contextvars``, so it crosses ``await`` boundaries and
    thread-local storage.

    Example::

        add_context(request_id="abc-123", customer_id="cust-001")
        logger.info("processing")  # includes request_id and customer_id
    """
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_context() -> None:
    """Clear all bound context variables."""
    structlog.contextvars.clear_contextvars()


def bind_event_context(**kwargs: Any) -> None:
    """Add business fields, such as user tier or order total, to the current wide event.

    Call it from handler code. Calls accumulate, and a later call overwrites a key an
    earlier call set. Outside handler code, the keys still bind to the current
    structlog context. The next handler invocation clears them. Inside a FastAPI
    endpoint under ``DomainContextMiddleware``, the fields also reach the HTTP wide
    event of that request.

    Example::

        @handle(PlaceOrder)
        def handle(self, command):
            bind_event_context(user_id=command.user_id, order_total=command.total)
    """
    structlog.contextvars.bind_contextvars(**kwargs)
    # Starlette runs the endpoint in a child task whose ``contextvars`` copy
    # the middleware cannot see, so the fields are also written to the
    # extras dict the middleware set up on ``g`` before ``call_next``.
    extras = _http_wide_event_extras()
    if extras is not None:
        extras.update(kwargs)


def unbind_event_context(*keys: str) -> None:
    """Remove *keys* from the current wide event context."""
    structlog.contextvars.unbind_contextvars(*keys)
    extras = _http_wide_event_extras()
    if extras is not None:
        for key in keys:
            extras.pop(key, None)


def _http_wide_event_extras() -> dict[str, Any] | None:
    """Return the HTTP wide-event extras dict, or ``None`` when it is absent.

    The dict is present only when ``DomainContextMiddleware`` has set it up for the
    current request. The function also returns ``None`` when it cannot reach ``g``,
    with no domain context or with a proxy lookup that raises. Callers then treat
    the failure the same as no middleware.
    """
    try:
        extras = g.get("_http_wide_event_extras")
    except (AttributeError, RuntimeError):
        return None
    return extras if isinstance(extras, dict) else None


def _reset_access_log_counters() -> None:
    if has_domain_context():
        g._access_log_repo_loads = 0
        g._access_log_repo_saves = 0
        g._access_log_events_raised = []
        g._access_log_uow_outcome = "no_uow"


def _get_correlation_context() -> tuple[str, str]:
    """Return the correlation and causation ids of the message in context, or ``""``."""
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


def _http_request_id() -> Any:
    """Return the request ID to log for the HTTP request in progress, or ``None``.

    A ``request_id`` that the application bound around the handler wins over the
    ID from the middleware.
    """
    request_id = g.get("_http_request_id") if has_domain_context() else None
    if request_id is None:
        return None
    return structlog.contextvars.get_contextvars().get("request_id", request_id)


def _extract_aggregate_info(item: Any, handler_cls: type) -> tuple[str, str]:
    """Return the aggregate name and id for *item*, or ``""`` for each one not found.

    The aggregate comes from the ``part_of`` of *item*, then of *handler_cls*.
    """
    aggregate = ""
    aggregate_id = ""

    part_of = getattr(getattr(item, "meta_", None), "part_of", None)
    if part_of is None:
        part_of = getattr(getattr(handler_cls, "meta_", None), "part_of", None)

    if part_of is not None:
        aggregate = part_of.__name__
        aggregate_id = _aggregate_id_from_stream(item, part_of)

    return aggregate, aggregate_id


def _aggregate_id_from_stream(item: Any, part_of: type) -> str:
    """Return the aggregate id in the stream name of *item*'s metadata.

    Returns ``""`` when the stream does not belong to *part_of*.
    """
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
    """Return the events raised, repository operations and UoW outcome from ``g``."""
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


# ``Domain.dispatch()`` runs a query handler without pushing a domain context.
_dispatching_domain: ContextVar["Domain | None"] = ContextVar(
    "protean_dispatching_domain", default=None
)


@contextmanager
def _use_logging_config_of(domain: "Domain") -> Iterator[None]:
    """Read ``[logging]`` from *domain* in the block when no domain context is active."""
    token = _dispatching_domain.set(domain)
    try:
        yield
    finally:
        _dispatching_domain.reset(token)


def get_logging_config_value[T](key: str, default: T) -> T:
    """Return a value from the ``[logging]`` config section of the current domain.

    Outside a domain context, a caller inside a :func:`_use_logging_config_of` block
    gets the value of that block's domain. Any other caller there gets ``default``,
    with no warning from ``current_domain``. An absent key, or a ``[logging]`` value
    that is not a table, also gives ``default`` with no warning. Callers such as
    per-query instrumentation run on a hot path.
    """
    domain = current_domain if has_domain_context() else _dispatching_domain.get()
    if domain is None:
        return default
    section = domain.config.get("logging", {})
    if not isinstance(section, dict):
        return default
    return cast(T, section.get(key, default))


def _get_slow_handler_threshold() -> float:
    """Return ``slow_handler_threshold_ms`` from the domain config, or 0 to disable.

    A value that is not a number, or is too large for a float, gives 500.
    """
    try:
        return float(get_logging_config_value("slow_handler_threshold_ms", 500))
    except (TypeError, ValueError, OverflowError):
        return 500.0


#: Level names that mean ERROR or above. ``structlog.stdlib.add_log_level`` maps
#: ``.exception()`` to ``"error"``. ``.fatal()`` gives ``"fatal"``, and the
#: documented ``level >= ERROR`` rule must include it.
_ERROR_LEVEL_NAMES: frozenset[str] = frozenset({"error", "critical", "fatal"})

#: Fields that a sampler sets on each event it keeps.
_SAMPLING_FIELDS: frozenset[str] = frozenset(
    {"sampling_decision", "sampling_rule", "sampling_rate"}
)


def _match_critical_stream(message_type: Any, patterns: Iterable[str]) -> bool:
    """Return whether ``message_type`` matches any ``fnmatch`` glob in ``patterns``.

    Matching is case-sensitive, so a pattern such as ``"Payment*"`` never matches a
    message type that differs only in case. A non-string message type never matches.
    """
    if not isinstance(message_type, str) or not message_type:
        return False
    return any(fnmatch.fnmatchcase(message_type, pattern) for pattern in patterns)


def _sample(
    status: Any,
    message_type: Any,
    is_error: bool,
    settings: "TailSamplingProcessor | TailSamplingFilter",
) -> tuple[str, float] | None:
    """Return the rule that keeps an event and its rate, or ``None`` to drop it.

    ``is_error`` says whether the event was logged at ``ERROR`` or above.
    """
    if settings.always_keep_errors and (status == "failed" or is_error):
        return "error", 1.0

    if settings.always_keep_slow and status == "slow":
        return "slow", 1.0

    if _match_critical_stream(message_type, settings.critical_streams):
        return "critical_stream", 1.0

    if random.random() < settings.default_rate:
        return "random", settings.default_rate

    return None


class TailSamplingProcessor:
    """Sample the wide events of ``protean.access`` in the structlog chain.

    Events from any other logger pass through unchanged. So does a stdlib record
    that ``ProcessorFormatter`` runs through the chain, and an event that already
    carries ``sampling_decision``. Each other ``protean.access`` event gets
    ``sampling_decision``, ``sampling_rule`` and ``sampling_rate``, or the processor
    raises :class:`structlog.DropEvent` to drop it. The processor applies the first
    rule that matches:

    1. Errors are kept: ``status == "failed"`` or log level >= ``ERROR``.
    2. Slow requests are kept: ``status == "slow"``.
    3. Critical streams are kept: ``message_type`` matches a ``critical_streams``
       glob.
    4. Anything else is kept at ``default_rate``.

    It covers direct ``structlog.get_logger("protean.access")`` call sites. Most
    Protean wide events are stdlib records, which :class:`TailSamplingFilter`
    samples.

    Args:
        default_rate: Share of the events that no other rule keeps, kept at random.
        always_keep_errors: Whether rule 1 applies.
        always_keep_slow: Whether rule 2 applies.
        critical_streams: ``fnmatch`` globs for rule 3.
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
        """Return *event_dict* with its sampling fields, or raise ``DropEvent``."""
        logger_name = event_dict.get("logger", "") or ""
        if logger_name != _ACCESS_LOGGER_NAME and not logger_name.startswith(
            _ACCESS_LOGGER_PREFIX
        ):
            return event_dict

        # ``ProcessorFormatter`` also runs this processor on stdlib records, and
        # marks each one with ``_record``. ``TailSamplingFilter`` samples those on
        # the logger. A ``DropEvent`` raised here would escape the logging call,
        # because a handler's ``emit`` catches only ``Exception``.
        if "_record" in event_dict or "sampling_decision" in event_dict:
            return event_dict

        level = str(event_dict.get("level", "")).lower()
        sampled = _sample(
            event_dict.get("status"),
            event_dict.get("message_type"),
            level in _ERROR_LEVEL_NAMES,
            self,
        )
        if sampled is None:
            raise structlog.DropEvent
        return _kept(event_dict, *sampled)


def _kept(event_dict: dict[str, Any], rule: str, rate: float) -> dict[str, Any]:
    event_dict["sampling_decision"] = "kept"
    event_dict["sampling_rule"] = rule
    event_dict["sampling_rate"] = rate
    return event_dict


class TailSamplingFilter(logging.Filter):
    """Sample the wide events of ``protean.access`` as stdlib records.

    Applies the rules of :class:`TailSamplingProcessor`. Protean attaches the filter
    to the ``protean.access`` and ``protean.access.http`` loggers, so it runs before
    any handler sees the record.
    Records outside the ``protean.access`` namespace are never dropped and get no
    sampling fields.

    A ``structlog.get_logger()`` event whose event dict carries
    ``sampling_decision``, ``sampling_rule`` and ``sampling_rate`` passes. The filter
    copies the three fields to the record and does not sample the event.

    The filter sets ``sampling_decision``, ``sampling_rule`` and ``sampling_rate``
    on a kept record. ``ExtraAdder`` carries them from a stdlib record into the
    rendered output. A ``get_logger()`` event renders from its event dict, which the
    filter leaves unchanged. For a dropped record, :meth:`filter` returns ``False`` and
    the record never reaches a handler.

    Args:
        default_rate: Share of the records that no other rule keeps, kept at random.
        always_keep_errors: Whether failed records and records at ERROR or above
            are always kept.
        always_keep_slow: Whether slow records are always kept.
        critical_streams: ``fnmatch`` globs of message types that are always kept.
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

        # ``TailSamplingProcessor`` sets all three fields on an event it keeps. It
        # passes an event on unsampled when application code set
        # ``sampling_decision``, so an event that lacks a field is sampled here.
        # Only ``wrap_for_formatter`` sets ``_logger``. A stdlib record can also have
        # a dict message, and no sampler has seen it.
        event = record.msg
        if (
            hasattr(record, "_logger")
            and isinstance(event, dict)
            and event.keys() >= _SAMPLING_FIELDS
        ):
            for field in _SAMPLING_FIELDS:
                setattr(record, field, event[field])
            return True

        sampled = _sample(
            getattr(record, "status", None),
            getattr(record, "message_type", None),
            record.levelno >= logging.ERROR,
            self,
        )
        if sampled is None:
            return False
        _annotate_record(record, *sampled)
        return True


def _annotate_record(record: logging.LogRecord, rule: str, rate: float) -> None:
    record.sampling_decision = "kept"
    record.sampling_rule = rule
    record.sampling_rate = rate


# A context variable reaches the child tasks and worker threads that run FastAPI
# endpoints. A value on ``g`` would be lost in a nested ``domain_context()``.
_serving: ContextVar[bool] = ContextVar("protean_serving", default=False)


@contextmanager
def _mark_serving() -> Iterator[None]:
    """Let the handlers that run in the block log under ``scope = "server"``."""
    token = _serving.set(True)
    try:
        yield
    finally:
        _serving.reset(token)


def _logs_completed_runs() -> bool:
    """Return whether ``[logging.access] scope`` lets this run log its INFO line."""
    access: dict[str, Any] = get_logging_config_value("access", {})
    return access.get("scope", "always") != "server" or _serving.get()


@contextmanager
def access_log_handler(
    kind: str, item: Any, handler_cls: type, handler_method_name: str
) -> Iterator[None]:
    """Time the handler in the block and log its wide event on exit.

    With ``[logging.access] scope = "server"``, a run that completes in time, inside
    or outside a domain context, logs nothing unless the engine or
    ``DomainContextMiddleware`` started it.

    The block starts with empty structlog contextvars. The outer context, such as
    request bindings from ``add_context()``, is saved on entry and restored on exit.
    The wide event carries the framework fields and the context the handler bound.
    A failure to emit it is logged at DEBUG and never raised.

    Args:
        kind: ``"command"``, ``"event"``, ``"query"`` or ``"projector"``.
        item: The command, event or query being handled.
        handler_cls: The handler class dispatching the item.
        handler_method_name: The handler method that runs.
    """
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

        app_context = structlog.contextvars.get_contextvars()

        structlog.contextvars.clear_contextvars()
        if saved_context:
            structlog.contextvars.bind_contextvars(**saved_context)

        # A failure to emit must not mask the handler's exception or fail a
        # successful handler.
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
    """Build the wide event of one handler run and log it."""
    message_type_name, message_id = _message_type_and_id(item)
    aggregate, aggregate_id = _extract_aggregate_info(item, handler_cls)
    correlation_id, causation_id = _get_correlation_context()
    events_raised, repo_operations, uow_outcome = _read_access_log_counters()

    handler_name = f"{handler_cls.__name__}.{handler_method_name}"
    status = _handler_status(error_info, duration_ms)

    # Drop app keys that collide with framework fields or stdlib LogRecord
    # attributes. Such a key would raise KeyError or overwrite the field.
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

    request_id = _http_request_id()
    if request_id is not None:
        # A ``request_id`` that the handler bound is already in the event.
        wide_event.setdefault("request_id", request_id)

    _log_wide_event(status, error_info, wide_event)


def _message_type_and_id(item: Any) -> tuple[Any, Any]:
    """Return the message type name and the message id of *item*.

    Returns ``"unknown"`` and ``""`` for a value that is absent.
    """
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
    """Return ``"failed"``, ``"slow"`` past the slow-handler threshold, or ``"ok"``."""
    if error_info is not None:
        return "failed"
    threshold = _get_slow_handler_threshold()
    return "slow" if (threshold > 0 and duration_ms > threshold) else "ok"


def _log_wide_event(
    status: str, error_info: Exception | None, wide_event: dict[str, Any]
) -> None:
    """Log *wide_event* on the access logger at the level *status* calls for.

    A slow handler's event also goes to the perf logger. ``[logging.access] scope``
    applies only to a run that completes in time.
    """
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
        # A separate logger lets slow-handler alerts route on their own.
        perf_logger.warning("slow_handler", extra=wide_event)
    elif _logs_completed_runs():
        access_logger.info("access.handler_completed", extra=wide_event)


def log_method_call(func: Callable[..., Any]) -> Callable[..., Any]:
    """Log the entry, exit and exception of each call to *func* at DEBUG level.

    Example::

        @log_method_call
        def handle(self, command):
            ...
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        logger = get_logger(func.__module__)

        logger.debug(
            "method_call_start",
            method=func.__name__,
            args=args[1:] if args else [],  # Leave out self.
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
        except Exception as e:
            logger.exception(
                "method_call_error",
                method=func.__name__,
                error=str(e),
            )
            raise

    return wrapper


def configure_for_testing() -> None:
    """Set the root logger to WARNING and remove its file handlers, for test runs.

    Call it from a test fixture, such as one in ``conftest.py``::

        from protean.utils.logging import configure_for_testing
        configure_for_testing()
    """
    root = logging.getLogger()
    root.setLevel(logging.WARNING)

    for handler in root.handlers[:]:
        if isinstance(handler, logging.FileHandler):
            root.removeHandler(handler)


def _build_shared_processors(
    extra_processors: list[Any] | None = None,
) -> list[Any]:
    """Build the ``foreign_pre_chain`` that prepares a ``logging.getLogger()`` record.

    ``ProcessorFormatter`` runs it on stdlib records only. A ``get_logger()`` event
    arrives already processed by the chain that ``_setup_structlog`` configures.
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
    """Return the JSON or console renderer that *format* and *env* select."""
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


class _ProteanProcessorFormatter(structlog.stdlib.ProcessorFormatter):
    """A ``ProcessorFormatter`` that also writes a stringified ``get_logger()`` event.

    The stock ``QueueHandler.prepare()`` turns the event dict in ``record.msg``
    into a string and keeps the ``_logger`` and ``_name`` attributes that
    ``wrap_for_formatter`` set. ``ProcessorFormatter`` would then call ``.copy()``
    on the string and drop the event. This formatter renders such a record as a
    ``logging.getLogger()`` record, with the string as its ``event``.
    """

    @override
    def format(self, record: logging.LogRecord) -> str:
        if hasattr(record, "_logger") and not isinstance(record.msg, dict):
            attrs = dict(vars(record))
            attrs.pop("_logger")
            attrs.pop("_name", None)
            record = logging.makeLogRecord(attrs)
        return super().format(record)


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
    return _ProteanProcessorFormatter(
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
    """Replace the root handlers with handlers that render through structlog.

    Every handler gets a ``structlog.stdlib.ProcessorFormatter`` with one
    renderer, which writes ``logging.getLogger()`` records and ``get_logger()``
    events alike: JSON in production, colored console in development.
    """
    root = logging.getLogger()
    root.setLevel(numeric_level)

    # A second configure_logging() call would otherwise add duplicate handlers.
    root.handlers = []

    shared_processors = _build_shared_processors(extra_processors)
    formatter = _build_processor_formatter(env, format, shared_processors)

    # CLI commands such as `protean ir show` write JSON to stdout, and logs there
    # would corrupt it. Container runtimes capture stderr too.
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(numeric_level)
    console.setFormatter(formatter)
    root.addHandler(console)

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

    for logger_name, logger_level in _NOISY_LOGGERS.items():
        logging.getLogger(logger_name).setLevel(logger_level)

    # Each branch clears the levels the other branch sets. A switch between DEBUG
    # and a quieter level then keeps none of the previous call's framework levels.
    if numeric_level == logging.DEBUG:
        for logger_name in _FRAMEWORK_LOGGERS_NORMAL:
            logging.getLogger(logger_name).setLevel(logging.NOTSET)
        logging.getLogger("protean").setLevel(logging.DEBUG)
    else:
        logging.getLogger("protean").setLevel(logging.NOTSET)
        for logger_name, logger_level in _FRAMEWORK_LOGGERS_NORMAL.items():
            logging.getLogger(logger_name).setLevel(logger_level)


def _setup_structlog(extra_processors: list[Any] | None = None) -> None:
    """Configure the structlog processor chain.

    The chain ends in ``ProcessorFormatter.wrap_for_formatter``, so a
    ``get_logger()`` event reaches the stdlib handler as its event dict in
    ``record.msg``. The handler's ``ProcessorFormatter`` renders the event, as it
    renders a ``logging.getLogger()`` record. A handler with a plain
    ``logging.Formatter`` writes the event dict's ``repr``.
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

    processors.append(structlog.stdlib.ProcessorFormatter.wrap_for_formatter)

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
