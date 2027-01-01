"""Logging filters and structlog processors that add context IDs and mask secrets."""

import logging
from collections.abc import Callable, Iterable, MutableMapping
from contextvars import ContextVar
from typing import Any, override

# True while the multi-worker supervisor's listener thread hands a worker's
# record to its handlers. The worker ran the context filters where its domain
# context and span were active. The listener thread has neither, so the
# filters keep the IDs already on the record.
_keep_record_context: ContextVar[bool] = ContextVar(
    "_keep_record_context", default=False
)

# The OpenTelemetry trace helpers load on first use. ``Domain.configure_logging``
# imports this module, and that import must not pull in ``opentelemetry`` while
# telemetry is disabled. After the first call, these variables cache the
# helpers, so a log record costs one attribute lookup and no import.
_OTEL_UNLOADED = object()
_get_current_span: Any = _OTEL_UNLOADED
_format_trace_id: Any = _OTEL_UNLOADED
_format_span_id: Any = _OTEL_UNLOADED


def _load_otel_helpers() -> None:
    """Load the OpenTelemetry trace helpers into the module-level variables.

    The variables become ``None`` when ``opentelemetry`` is not installed, so later
    calls skip the import.
    """
    global _get_current_span, _format_trace_id, _format_span_id
    try:
        from opentelemetry.trace import (  # noqa: PLC0415
            format_span_id,
            format_trace_id,
            get_current_span,
        )
    except ImportError:
        _get_current_span = None
        _format_trace_id = None
        _format_span_id = None
        return
    _get_current_span = get_current_span
    _format_trace_id = format_trace_id
    _format_span_id = format_span_id


def _get_correlation_context() -> tuple[str, str]:
    """Return the correlation and causation IDs of the active domain context.

    The IDs come from ``g.message_in_context.metadata.domain`` when a message is in
    scope. Otherwise they come from ``g.correlation_id`` and ``g.causation_id``.
    HTTP middleware, CLI commands and background jobs set those attributes to tag
    log records before any domain message exists. They are the documented
    extension point for this. Each ID is ``""`` when nothing sets it.

    The function uses the public ``has_domain_context()`` and the ``g`` proxy, and
    never reads the private context stack.
    """
    try:
        from protean.domain.context import has_domain_context  # noqa: PLC0415
        from protean.utils.globals import g  # noqa: PLC0415
    except ImportError:
        return ("", "")

    if not has_domain_context():
        return ("", "")

    msg = g.get("message_in_context")
    if msg is not None:
        metadata = getattr(msg, "metadata", None)
        domain_meta = getattr(metadata, "domain", None) if metadata else None
        if domain_meta is not None:
            return (
                domain_meta.correlation_id or "",
                domain_meta.causation_id or "",
            )

    return (g.get("correlation_id", "") or "", g.get("causation_id", "") or "")


def _get_otel_trace_context() -> tuple[str, str, int]:
    """Return ``(trace_id, span_id, trace_flags)`` for the active OpenTelemetry span.

    ``trace_id`` is 32 hex characters, ``span_id`` is 16 hex characters, and
    ``trace_flags`` is the integer ``0`` or ``1``. The result is ``("", "", 0)``
    when ``opentelemetry`` is not installed or no valid span is active. The
    ``telemetry`` extra that provides ``opentelemetry`` is optional.
    """
    if _get_current_span is _OTEL_UNLOADED:
        _load_otel_helpers()
    if _get_current_span is None:
        return ("", "", 0)

    span = _get_current_span()
    ctx = span.get_span_context()
    if not ctx.is_valid:
        return ("", "", 0)

    return (
        _format_trace_id(ctx.trace_id),
        _format_span_id(ctx.span_id),
        int(ctx.trace_flags),
    )


class ProteanCorrelationFilter(logging.Filter):
    """Add ``correlation_id`` and ``causation_id`` to each stdlib log record.

    The filter takes the values from ``g.message_in_context.metadata.domain``.
    When no message is in scope, it takes ``g.correlation_id`` and
    ``g.causation_id``. Outside any domain context, it sets both attributes to
    ``""``. A formatter that references ``%(correlation_id)s`` then never raises
    ``KeyError``.

    The filter never suppresses records: it always returns ``True``.

    Attach the filter to the root logger's handlers. Python runs a filter on the
    root logger itself only for records logged on the root logger. Records from a
    child logger, such as ``logging.getLogger("myapp.orders")``, skip it.

    Example::

        import logging
        from protean.integrations.logging import ProteanCorrelationFilter

        for handler in logging.getLogger().handlers:
            handler.addFilter(ProteanCorrelationFilter())
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if _keep_record_context.get() and hasattr(record, "correlation_id"):
            return True
        correlation_id, causation_id = _get_correlation_context()
        record.correlation_id = correlation_id
        record.causation_id = causation_id
        return True


class OTelTraceContextFilter(logging.Filter):
    """Add the current OpenTelemetry span's trace context to each stdlib log record.

    The filter sets ``record.trace_id`` (32 hex characters), ``record.span_id`` (16
    hex characters) and ``record.trace_flags`` (``int``).

    When ``opentelemetry`` is not installed or no valid span is active,
    ``trace_id`` and ``span_id`` are ``""`` and ``trace_flags`` is ``0``.
    The filter never suppresses records: it always returns ``True``.

    Attach the filter to the root logger's handlers. Python runs a filter on the
    root logger itself only for records logged on the root logger. Records from a
    child logger, such as ``logging.getLogger("myapp.orders")``, skip it.

    Example::

        import logging
        from protean.integrations.logging import OTelTraceContextFilter

        for handler in logging.getLogger().handlers:
            handler.addFilter(OTelTraceContextFilter())
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if _keep_record_context.get() and hasattr(record, "trace_id"):
            return True
        trace_id, span_id, trace_flags = _get_otel_trace_context()
        record.trace_id = trace_id
        record.span_id = span_id
        record.trace_flags = trace_flags
        return True


def protean_correlation_processor(
    logger: Any, method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Add the correlation and causation IDs of the domain context to the event dict.

    The IDs come from the ``g.message_in_context`` metadata. When no message is in
    scope, they come from ``g.correlation_id`` and ``g.causation_id``. Both keys
    are ``""`` when no context is available.

    Example::

        import structlog
        from protean.integrations.logging import protean_correlation_processor

        structlog.configure(
            processors=[
                protean_correlation_processor,
                structlog.dev.ConsoleRenderer(),
            ]
        )
    """
    correlation_id, causation_id = _get_correlation_context()
    event_dict["correlation_id"] = correlation_id
    event_dict["causation_id"] = causation_id
    return event_dict


def protean_otel_processor(
    logger: Any, method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Add the current OpenTelemetry span's trace context to the structlog event.

    The keys are ``trace_id`` (32 hex characters), ``span_id`` (16 hex
    characters) and ``trace_flags`` (``int``). When ``opentelemetry`` is not
    installed or no valid span is active, they are ``""``, ``""`` and ``0``.

    Example::

        import structlog
        from protean.integrations.logging import protean_otel_processor

        structlog.configure(
            processors=[
                protean_otel_processor,
                structlog.dev.ConsoleRenderer(),
            ]
        )
    """
    trace_id, span_id, trace_flags = _get_otel_trace_context()
    event_dict["trace_id"] = trace_id
    event_dict["span_id"] = span_id
    event_dict["trace_flags"] = trace_flags
    return event_dict


#: Stdlib ``LogRecord`` attributes that belong to the logging contract. They
#: include timestamps, source info and levels. A user ``extra`` field must never
#: overwrite them. Redaction must never change them. Other subsystems, such as
#: :mod:`protean.utils.logging`, share the constant.
LOG_RECORD_RESERVED_ATTRS: frozenset[str] = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "process",
        "processName",
        "message",
        "asctime",
        "taskName",
    }
)


#: Keys whose values log output shows as ``[REDACTED]``, matched ignoring case.
#: Operators add keys through ``[logging].redact`` in ``domain.toml``.
DEFAULT_REDACT_KEYS: tuple[str, ...] = (
    "password",
    "token",
    "secret",
    "api_key",
    "authorization",
    "cookie",
    "session",
    "csrf",
)

_REDACTED = "[REDACTED]"

# The depth cap stops a pathological payload from causing unbounded traversal.
# Deeper structures stay as they are, because redaction is a best-effort hygiene
# filter and no security boundary.
_MAX_REDACT_DEPTH = 5


def _build_key_set(redact: Iterable[str] | None) -> frozenset[str]:
    """Return the lowercased redact keys, always including ``DEFAULT_REDACT_KEYS``.

    A configured list adds to the defaults. An operator who supplies a custom list
    therefore still masks core fields such as ``password`` and ``token``.
    """
    defaults = (k.lower() for k in DEFAULT_REDACT_KEYS)
    if not redact:
        return frozenset(defaults)
    return frozenset(defaults) | frozenset(k.lower() for k in redact)


def _redact(value: Any, keys: frozenset[str], depth: int) -> Any:
    """Return ``value`` with the values of keys in ``keys`` set to ``[REDACTED]``.

    The function recurses into ``dict`` and ``list`` up to ``_MAX_REDACT_DEPTH``
    levels and matches keys ignoring case. Other value types come back unchanged.
    The input is never changed in place.
    """
    if depth >= _MAX_REDACT_DEPTH:
        return value

    if isinstance(value, dict):
        return {
            k: (
                _REDACTED
                if isinstance(k, str) and k.lower() in keys
                else _redact(v, keys, depth + 1)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(item, keys, depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact(item, keys, depth + 1) for item in value)
    return value


class ProteanRedactionFilter(logging.Filter):
    """Mask sensitive fields on stdlib log records.

    The filter sets a record attribute to ``"[REDACTED]"`` when the attribute name
    matches a redact key. The match ignores case. Keys inside nested ``dict`` and
    ``list`` values are masked the same way, down to a fixed depth. A ``dict``
    message, such as the event dict of a ``get_logger()`` call, is masked the same
    way. The other standard ``LogRecord`` attributes in :data:`LOG_RECORD_RESERVED_ATTRS`
    are never changed. The filter never suppresses records: it always
    returns ``True``.

    Attach the filter to the root logger's handlers. Python runs a filter on the
    root logger itself only for records logged on the root logger. Records from a
    child logger, such as ``logging.getLogger("myapp.orders")``, skip it.

    Add it after ``ProteanCorrelationFilter`` and ``OTelTraceContextFilter``.
    Filters run in the order they were added. Those two filters write
    ``correlation_id``, ``causation_id``, ``trace_id`` and ``span_id`` onto the
    record. A redaction filter added before them cannot mask those IDs.

    Example::

        import logging
        from protean.integrations.logging import ProteanRedactionFilter

        for handler in logging.getLogger().handlers:
            handler.addFilter(ProteanRedactionFilter(["password"]))

    Args:
        redact: Extra keys to mask, on top of :data:`DEFAULT_REDACT_KEYS`, which
            are always masked.
    """

    def __init__(self, redact: Iterable[str] | None = None) -> None:
        super().__init__()
        self._keys = _build_key_set(redact)

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        for attr_name in list(vars(record).keys()):
            if attr_name in LOG_RECORD_RESERVED_ATTRS:
                continue
            if attr_name.lower() in self._keys:
                setattr(record, attr_name, _REDACTED)
                continue
            value = getattr(record, attr_name)
            if isinstance(value, (dict, list, tuple)):
                setattr(record, attr_name, _redact(value, self._keys, 0))
        # A dict msg with args is a %-format template: masking would drop its
        # placeholders and getMessage() would raise.
        if isinstance(record.msg, dict) and not record.args:
            record.msg = _redact(record.msg, self._keys, 0)
        return True


def make_redaction_processor(
    redact: Iterable[str] | None = None,
) -> Callable[[Any, str, MutableMapping[str, Any]], MutableMapping[str, Any]]:
    """Build a structlog processor that masks sensitive fields in the event dict.

    The processor replaces the value of an event dict key with
    ``"[REDACTED]"`` when the key matches a redact key, ignoring case. Keys
    inside nested ``dict`` and ``list`` values are masked the same way, down
    to a fixed depth. Non-string keys are left alone.

    Example::

        import structlog
        from protean.integrations.logging import make_redaction_processor

        structlog.configure(
            processors=[
                make_redaction_processor(["password", "token"]),
                structlog.processors.JSONRenderer(),
            ]
        )

    Args:
        redact: Extra keys to mask, on top of :data:`DEFAULT_REDACT_KEYS`, which
            are always masked.
    """
    keys = _build_key_set(redact)

    def _processor(
        logger: Any, method: str, event_dict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        for k in list(event_dict.keys()):
            if not isinstance(k, str):
                continue
            if k.lower() in keys:
                event_dict[k] = _REDACTED
                continue
            value = event_dict[k]
            if isinstance(value, (dict, list, tuple)):
                event_dict[k] = _redact(value, keys, 0)
        return event_dict

    return _processor


def protean_redaction_processor(
    logger: Any, method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Mask the :data:`DEFAULT_REDACT_KEYS` in a structlog event dict.

    The processor matches ``make_redaction_processor()`` called with no arguments,
    and a structlog pipeline can use it directly::

        structlog.configure(
            processors=[
                protean_redaction_processor,
                structlog.processors.JSONRenderer(),
            ]
        )
    """
    return _DEFAULT_REDACTION_PROCESSOR(logger, method, event_dict)


_DEFAULT_REDACTION_PROCESSOR = make_redaction_processor()


_security_logger = logging.getLogger("protean.security")
_snapshot_logger = logging.getLogger("protean.snapshot")

#: These constants name the event types on the ``protean.security`` logger.
#: Every call site uses the constants. The spelling in each log record then
#: matches what operators query in log aggregators.
SECURITY_EVENT_INVARIANT_FAILED = "invariant_failed"
SECURITY_EVENT_VALIDATION_FAILED = "validation_failed"
SECURITY_EVENT_INVALID_OPERATION = "invalid_operation"
SECURITY_EVENT_INVALID_STATE = "invalid_state"

#: Event type on the ``protean.snapshot`` logger, a constant for the same reason
#: as the security event types.
SNAPSHOT_EVENT_DISCARDED = "snapshot_discarded"


def _emit_wide_event(
    logger: logging.Logger, event_type: str, fields: dict[str, Any]
) -> None:
    """Log a WARNING wide event on ``logger``.

    The logging contract reserves the stdlib ``LogRecord`` attribute names, so the
    function drops fields with those names.
    """
    correlation_id, causation_id = _get_correlation_context()
    extra = {k: v for k, v in fields.items() if k not in LOG_RECORD_RESERVED_ATTRS}
    extra.setdefault("correlation_id", correlation_id)
    extra.setdefault("causation_id", causation_id)
    logger.warning(event_type, extra=extra)


def log_security_event(event_type: str, **fields: Any) -> None:
    """Log a WARNING on the ``protean.security`` logger.

    The logger carries invariant violations and validation failures that cross a
    domain boundary. It also carries other signals that operators may route to a
    SIEM or an alerting pipeline.

    The function takes ``correlation_id`` and ``causation_id`` from the active
    domain context when it has them. A caller passes only domain fields, such as
    ``aggregate``, ``aggregate_id`` and ``invariant``. The function drops each key
    that collides with a stdlib ``LogRecord`` attribute and gives no notice. Those
    attribute names belong to the logging contract.
    """
    _emit_wide_event(_security_logger, event_type, fields)


def log_snapshot_event(event_type: str, **fields: Any) -> None:
    """Log a WARNING on the ``protean.snapshot`` logger.

    The logger carries snapshot lifecycle signals that an operator may act on.
    One example is a snapshot discarded because it predates the current aggregate
    schema. As in ``log_security_event``, the function takes ``correlation_id``
    and ``causation_id`` from the active domain context. It drops keys that
    collide with stdlib ``LogRecord`` attributes.
    """
    _emit_wide_event(_snapshot_logger, event_type, fields)


__all__ = [
    "DEFAULT_REDACT_KEYS",
    "LOG_RECORD_RESERVED_ATTRS",
    "SECURITY_EVENT_INVALID_OPERATION",
    "SECURITY_EVENT_INVALID_STATE",
    "SECURITY_EVENT_INVARIANT_FAILED",
    "SECURITY_EVENT_VALIDATION_FAILED",
    "SNAPSHOT_EVENT_DISCARDED",
    "OTelTraceContextFilter",
    "ProteanCorrelationFilter",
    "ProteanRedactionFilter",
    "log_security_event",
    "log_snapshot_event",
    "make_redaction_processor",
    "protean_correlation_processor",
    "protean_otel_processor",
    "protean_redaction_processor",
]
