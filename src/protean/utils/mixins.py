"""Handler decorators, and the dispatch, retry and tracing that handlers share."""

import functools
import importlib
import logging
import sys
import time
from collections.abc import Callable, Collection
from datetime import timedelta
from typing import Any, ClassVar, TypeVar, cast, override

from protean.core.command import Command
from protean.core.event import Event
from protean.core.query import Query
from protean.core.unit_of_work import UnitOfWork, _uow_stack
from protean.exceptions import (
    ConfigurationError,
    ExpectedVersionError,
    IncorrectUsageError,
    SendError,
)
from protean.utils import DomainObjects
from protean.utils.class_form import check_not_pending
from protean.utils.consume_idempotency import resolve_dispatch_context, run_once
from protean.utils.eventing import Message
from protean.utils.globals import _domain_now, current_domain, g
from protean.utils.logging import access_log_handler
from protean.utils.telemetry import (
    DomainMetrics,
    describe_exception,
    get_domain_metrics,
    set_span_error,
)

logger = logging.getLogger(__name__)


_VERSION_RETRY_DEFAULTS = {
    "enabled": True,
    "max_retries": 3,
    "base_delay_seconds": 0.05,
    "max_delay_seconds": 1.0,
}

# Transient retry re-runs a handler after a transient infrastructure failure.
# Examples are a dropped connection, a timeout and a failed send to an external
# service. Version retry above re-runs a handler after a version conflict. Transient
# retry is off by default. ``server.transient_retry`` turns it on for the domain.
# The class keyword ``retries`` turns it on for one command handler.
#
# Each default exception must be transient, so that a retry can succeed.
# ``ConnectionError`` and ``TimeoutError`` are builtin I/O failures. Application code
# raises ``SendError`` for a failed send to an external service. Validation,
# business-rule and database constraint errors must never be retried by default.
_TRANSIENT_RETRY_DEFAULTS = {
    "enabled": False,
    "max_retries": 3,
    "backoff": "exponential",
    "base_delay_seconds": 0.1,
    "max_delay_seconds": 5.0,
    "exceptions": (ConnectionError, TimeoutError, SendError),
}

_VALID_BACKOFF_STRATEGIES = ("exponential", "linear", "fixed")


# ``[server]`` tables already warned about. The config is read on every
# handler call, so without this the warning would repeat for every message.
_warned_version_retry_configs: set[str] = set()


def _get_version_retry_config() -> dict[str, Any]:
    """Return the version retry config of the active domain.

    Returns the defaults when no domain is active. A test that calls a handler with
    no domain context is one such case. The defaults also apply to a value that is
    not a table. They apply as well to a value that ``int()`` or ``float()`` cannot
    convert, such as ``max_retries = inf``. In both of these cases, a warning is
    logged once per distinct ``[server]`` table.
    """
    from protean.domain.context import has_domain_context  # noqa: PLC0415

    if not has_domain_context():
        return dict(_VERSION_RETRY_DEFAULTS)

    server_config = current_domain.config.get("server", {})
    cfg = (
        server_config.get("version_retry", {})
        if isinstance(server_config, dict)
        else None
    )
    if not isinstance(cfg, dict):
        detail = (
            f"`server.version_retry` is a {type(cfg).__name__}, not a table"
            if isinstance(server_config, dict)
            else f"`server` is a {type(server_config).__name__}, not a table"
        )
        _warn_invalid_version_retry_config(server_config, detail, exc_info=False)
        return dict(_VERSION_RETRY_DEFAULTS)

    enabled = cfg.get("enabled", _VERSION_RETRY_DEFAULTS["enabled"])
    max_retries = cfg.get("max_retries", _VERSION_RETRY_DEFAULTS["max_retries"])
    base_delay = cfg.get(
        "base_delay_seconds", _VERSION_RETRY_DEFAULTS["base_delay_seconds"]
    )
    max_delay = cfg.get(
        "max_delay_seconds", _VERSION_RETRY_DEFAULTS["max_delay_seconds"]
    )
    try:
        return {
            "enabled": enabled,
            "max_retries": int(max_retries),
            "base_delay_seconds": float(base_delay),
            "max_delay_seconds": float(max_delay),
        }
    except (TypeError, ValueError, OverflowError):
        _warn_invalid_version_retry_config(
            server_config, f"version_retry = {cfg!r}", exc_info=True
        )
    return dict(_VERSION_RETRY_DEFAULTS)


def _warn_invalid_version_retry_config(
    server_config: Any, detail: str, *, exc_info: bool
) -> None:
    """Warn about an unreadable ``[server]`` table, once per distinct table.

    The message carries *detail*, which names only the ``version_retry`` value.
    The rest of ``[server]`` can hold credentials, so it stays out of the log.
    """
    seen = repr(server_config)
    if seen not in _warned_version_retry_configs:
        _warned_version_retry_configs.add(seen)
        logger.warning(
            "Invalid `server.version_retry` configuration (%s); using the defaults",
            detail,
            exc_info=exc_info,
        )


@functools.cache
def _import_exception_type(path: str) -> type[BaseException]:
    """Return the exception class at a dotted path or a bare builtin name.

    ``"builtins.ConnectionError"`` and ``"ConnectionError"`` both give
    :class:`ConnectionError`. The cache imports each path once. Without it, each
    handler call that resolves the config would import the path again.
    """
    module_name, _, attr = path.rpartition(".")
    if not module_name:
        module_name, attr = "builtins", path
    try:
        obj = getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise ConfigurationError(
            f"Cannot resolve transient retry exception `{path}`"
        ) from exc
    if not (isinstance(obj, type) and issubclass(obj, BaseException)):
        raise ConfigurationError(
            f"Transient retry entry `{path}` is not an exception type"
        )
    return obj


def _coerce_bool(value: Any) -> bool:
    """Return a config flag as a bool, and read a string by its meaning.

    ``"true"``, ``"1"``, ``"yes"`` and ``"on"`` are ``True``, and any other string
    is ``False``. ``bool("false")`` is ``True``. A plain ``bool()`` would then enable
    a feature when the config arrives as a string, such as through ``${VAR}``
    substitution.
    """
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


def _resolve_exception_types(specs: Any) -> tuple[type[BaseException], ...]:
    """Return an exception spec as a tuple of exception classes.

    The spec is one exception class, one dotted-path string, or an iterable of
    both. ``domain.toml`` gives the iterable form.
    """
    if isinstance(specs, type) and issubclass(specs, BaseException):
        return (specs,)

    # Wrap a lone dotted-path string, so the loop does not iterate over its
    # characters.
    iterable: Any = [specs] if isinstance(specs, str) else specs

    try:
        iterator = iter(iterable)
    except TypeError as e:
        raise ConfigurationError(
            f"Invalid transient retry exceptions `{specs!r}`; expected an "
            f"exception type, a dotted-path string, or a list of them"
        ) from e

    resolved: list[type[BaseException]] = []
    for spec in iterator:
        if isinstance(spec, str):
            resolved.append(_import_exception_type(spec))
        elif isinstance(spec, type) and issubclass(spec, BaseException):
            resolved.append(spec)
        else:
            raise ConfigurationError(
                f"Invalid transient retry exception `{spec!r}`; expected an "
                f"exception type or dotted-path string"
            )
    return tuple(resolved)


def _version_retry_limit(cfg: dict[str, Any]) -> int:
    """Return how many times version retry may re-run a handler, or 0 when it is off."""
    return int(cfg["max_retries"]) if cfg["enabled"] and cfg["max_retries"] > 0 else 0


def _get_transient_retry_config(instance: Any = None) -> dict[str, Any]:
    """Return the transient retry policy in force for the handler *instance*.

    The handler's ``retries``, ``backoff`` and ``retry_exceptions`` options come
    first, then the ``server.transient_retry`` config, then
    :data:`_TRANSIENT_RETRY_DEFAULTS`. The returned ``max_retries`` is ``0`` whenever
    the policy is inactive, so callers can test that value alone.
    """
    cfg: dict[str, Any] = dict(_TRANSIENT_RETRY_DEFAULTS)
    # The exception specs are imported below only when the policy is active. The
    # common disabled path then runs no import.
    exception_spec: Any = None

    try:
        if current_domain:
            raw = current_domain.config.get("server", {}).get("transient_retry", {})
            cfg["enabled"] = _coerce_bool(raw.get("enabled", cfg["enabled"]))
            cfg["max_retries"] = int(raw.get("max_retries", cfg["max_retries"]))
            cfg["backoff"] = raw.get("backoff", cfg["backoff"])
            cfg["base_delay_seconds"] = float(
                raw.get("base_delay_seconds", cfg["base_delay_seconds"])
            )
            cfg["max_delay_seconds"] = float(
                raw.get("max_delay_seconds", cfg["max_delay_seconds"])
            )
            exception_spec = raw.get("exceptions")
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        # The section is not a table, or one of its values is not a number.
        # TOML allows ``inf``, and ``int(inf)`` raises OverflowError.
        logger.warning(
            "Invalid [server.transient_retry] config (%r), using the defaults",
            exc,
        )
        cfg = dict(_TRANSIENT_RETRY_DEFAULTS)
        exception_spec = None

    # The domain toggle gates only the default. A per-handler `retries` value
    # overrides it either way.
    if not cfg["enabled"]:
        cfg["max_retries"] = 0

    meta = getattr(instance, "meta_", None)
    if meta is not None:
        retries = getattr(meta, "retries", None)
        if retries is not None:
            cfg["max_retries"] = int(retries)
        backoff = getattr(meta, "backoff", None)
        if backoff is not None:
            cfg["backoff"] = backoff
        retry_exceptions = getattr(meta, "retry_exceptions", None)
        if retry_exceptions is not None:
            exception_spec = retry_exceptions

    max_retries = max(0, cfg["max_retries"])
    cfg["max_retries"] = max_retries

    if cfg["backoff"] not in _VALID_BACKOFF_STRATEGIES:
        raise ConfigurationError(
            f"Invalid transient retry backoff `{cfg['backoff']}`; "
            f"choose from {_VALID_BACKOFF_STRATEGIES}"
        )

    # The wrapper ignores the exception set when retries are inactive.
    if max_retries > 0 and exception_spec is not None:
        cfg["exceptions"] = _resolve_exception_types(exception_spec)

    return cfg


def _transient_backoff_delay(
    strategy: str, attempt: int, base_delay: float, max_delay: float
) -> float:
    """Return the backoff delay of retry number ``attempt``, capped at ``max_delay``."""
    if strategy == "fixed":
        delay = base_delay
    elif strategy == "linear":
        delay = base_delay * (attempt + 1)
    else:
        delay = base_delay * (2**attempt)
    return min(delay, max_delay)


def _record_handler_retry(instance: Any, exc: BaseException) -> None:
    """Increment the ``protean.handler.retried`` counter for a transient retry."""
    try:
        if not current_domain:
            return

        element_type = getattr(instance, "element_type", None)
        get_domain_metrics(current_domain).handler_retried.add(
            1,
            {
                "handler_name": type(instance).__name__,
                "handler_type": element_type.value if element_type else "unknown",
                "exception": type(exc).__name__,
            },
        )
    except Exception:  # A metrics failure must never break the retry path.
        logger.debug(
            "Could not record the handler retry metric for %s",
            type(instance).__name__,
            exc_info=True,
        )


def _deadline_exceeded_after(delay: float) -> bool:
    """Return whether the command's deadline passes within ``delay`` seconds.

    A retry past the deadline would run the handler after its timeout. The engine
    skips expired commands, and ``raise_if_expired`` rejects them synchronously. The
    retry loop likewise stops before an attempt that would start expired. Returns
    ``False`` for an event and for a command with no deadline. With no active domain
    context it also returns ``False`` and does not raise. This covers a handler
    called directly in a script or test.
    """
    try:
        msg = g.get("message_in_context")
    except AttributeError:
        return False
    headers = getattr(getattr(msg, "metadata", None), "headers", None)
    if headers is None or getattr(headers, "deadline", None) is None:
        return False
    next_attempt_at = _domain_now() + timedelta(seconds=delay)
    return bool(headers.is_expired(next_attempt_at))


def _carry_discarded_failures(
    handler_cls: type,
    item: Any,
    failures: list[Exception],
    exc: BaseException,
) -> None:
    """Report the failures collected before *exc* ended dispatch.

    The report is a note on *exc* and an error log record. Both early exits from the
    dispatch loop leave `failures` unreported. Nothing downstream reads them. A
    version conflict is classified by type. The engine catches `Exception`, so an
    interrupt never reaches `handle_error`.
    """
    if not failures:
        return

    # Each of the two steps below catches its own errors. A user exception with a
    # broken __str__ would otherwise raise here and replace *exc*, and so would one
    # whose `__notes__` is not a list. *exc* can be an interrupt or an
    # ExpectedVersionError.
    try:
        # One group keeps the note within the length bound of `describe_exception`,
        # because a handler can register many methods for one event.
        exc.add_note(
            describe_exception(
                ExceptionGroup(
                    f"{handler_cls.__name__}: dispatch of "
                    f"{type(item).__name__} ended early; these handler "
                    f"failures were not raised",
                    failures,
                )
            )
        )
    except Exception as note_error:  # noqa: BLE001 - must not replace the exception it annotates
        logger.debug("Could not note the discarded failures: %r", note_error)

    try:
        logger.error(
            "handler.sibling_failures_discarded",
            extra={
                "handler": handler_cls.__name__,
                "item": type(item).__name__,
                "discarded": len(failures),
            },
            exc_info=failures[0],
        )
    except Exception as log_error:  # noqa: BLE001 - logging is broken, so warn on stderr
        print(
            f"Warning: could not log {len(failures)} discarded handler failures: "
            f"{describe_exception(log_error)}",
            file=sys.stderr,
        )


def _invoke_in_uow(
    fn: Callable[..., Any],
    instance: Any,
    target_obj: Any,
    idempotency: Any,
) -> Any:
    """Run the handler method *fn* once inside a fresh ``UnitOfWork``.

    When *idempotency* is a ``(repo, message_id, handler_id)`` triple, a
    message already marked as processed is skipped and returns None, and a
    newly processed one is marked in the same ``UnitOfWork``. A skipped
    message's marker may still hold broker messages, which are sent again (see
    ``run_once``).
    """
    with UnitOfWork():
        if idempotency is not None:
            repo, message_id, handler_id = idempotency
            return run_once(
                repo, message_id, handler_id, lambda: fn(instance, target_obj)
            )
        return fn(instance, target_obj)


def _version_retry_delay(
    fn: Callable[..., Any],
    attempt: int,
    version_max: int,
    version_cfg: dict[str, Any],
) -> float | None:
    """Return the wait before version retry *attempt* of *fn*.

    Returns ``None`` when the conflict should propagate.
    """
    if attempt >= version_max:
        return None
    # Version (OCC) retry is always exponential.
    delay = _transient_backoff_delay(
        "exponential",
        attempt,
        version_cfg["base_delay_seconds"],
        version_cfg["max_delay_seconds"],
    )
    if _deadline_exceeded_after(delay):
        logger.debug(
            "Command deadline would elapse before retrying %s; stopping version retry",
            fn.__qualname__,
        )
        return None
    logger.debug(
        "Version conflict in %s, retrying (%d/%d) after %.3fs",
        fn.__qualname__,
        attempt + 1,
        version_max,
        delay,
    )
    return delay


def _transient_retry_delay(
    fn: Callable[..., Any],
    exc: BaseException,
    attempt: int,
    transient_cfg: dict[str, Any],
) -> float | None:
    """Return the wait before transient retry *attempt* of *fn* after *exc*.

    Returns ``None`` when *exc* should propagate.
    """
    transient_max = transient_cfg["max_retries"]
    if attempt >= transient_max:
        return None
    delay = _transient_backoff_delay(
        transient_cfg["backoff"],
        attempt,
        transient_cfg["base_delay_seconds"],
        transient_cfg["max_delay_seconds"],
    )
    if _deadline_exceeded_after(delay):
        logger.debug(
            "Command deadline would elapse before retrying %s; "
            "stopping transient retry",
            fn.__qualname__,
        )
        return None
    logger.debug(
        "Transient error %s in %s, retrying (%d/%d) after %.3fs",
        type(exc).__name__,
        fn.__qualname__,
        attempt + 1,
        transient_max,
        delay,
    )
    return delay


def _run_with_retries(
    fn: Callable[..., Any],
    instance: Any,
    target_obj: Any,
    idempotency: Any,
    version_cfg: dict[str, Any],
    transient_cfg: dict[str, Any],
) -> Any:
    """Run *fn* through ``_invoke_in_uow`` and re-run it under the retry policies.

    Raises the last exception once a policy's attempts are used up or the next
    attempt would start past the command deadline.
    """
    version_max = _version_retry_limit(version_cfg)
    # `except ()` matches nothing, so an empty tuple turns off the transient branch.
    transient_excs: tuple[type[BaseException], ...] = (
        transient_cfg["exceptions"] if transient_cfg["max_retries"] > 0 else ()
    )

    version_attempt = 0
    transient_attempt = 0
    while True:
        try:
            return _invoke_in_uow(fn, instance, target_obj, idempotency)
        except ExpectedVersionError:
            delay = _version_retry_delay(fn, version_attempt, version_max, version_cfg)
            if delay is None:
                raise
            version_attempt += 1
            time.sleep(delay)
        except transient_excs as exc:
            delay = _transient_retry_delay(fn, exc, transient_attempt, transient_cfg)
            if delay is None:
                raise
            _record_handler_retry(instance, exc)
            transient_attempt += 1
            time.sleep(delay)


_Owner = TypeVar("_Owner")
_Message = TypeVar("_Message")
_Result = TypeVar("_Result")


class handle:
    """Mark a handler method of an event handler, command handler or process manager.

    An event handler or a command handler passes only ``target_cls``::

        @handle(OrderPlaced)
        def on_order_placed(self, event): ...

    A process manager handler must also pass ``correlate``. ``start`` and ``end``
    control the process manager lifecycle::

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_order_placed(self, event): ...

    Args:
        target_cls: The message class. An event handler also accepts a string, and
            every other handler refuses one at ``domain.init()``. The string is an
            event type such as ``"Customers.CustomerFact.v1"`` for an event with no
            local class, or ``"$any"`` for a wildcard handler that receives every
            event in the stream that no other method of the class handles.
        start: Whether the method creates a process manager instance when none
            exists for the event's correlation value.
        correlate: Required for a process manager. The name of the event field
            that holds the correlation value, or a mapping of a process manager
            field to that event field. Only the event field is read from the
            mapping.
        end: Whether the process manager is complete after the method returns.
    """

    def __init__(
        self,
        target_cls: type | str,
        start: bool = False,
        correlate: str | dict[str, str] | None = None,
        end: bool = False,
    ) -> None:
        self._target_cls = target_cls
        self._start = start
        self._correlate = correlate
        self._end = end

    def __call__(
        self, fn: Callable[[_Owner, _Message], _Result]
    ) -> Callable[[_Owner, _Message], _Result]:
        """Return *fn* wrapped with retries and marked for the handler map."""

        @functools.wraps(fn)
        def wrapper(instance: Any, target_obj: Any) -> Any:
            # Each retry policy keeps its own attempt counter and backoff. Each
            # attempt runs in a fresh UnitOfWork, so a failed attempt rolls back
            # before the retry.
            #
            # A handler does not retry when a UnitOfWork is already active, as in a
            # nested `domain.process(..., asynchronous=False)` or a call from a
            # `@use_case`. Its UnitOfWork joins an outer one of the same domain, and
            # without savepoints a failed attempt has already marked the whole
            # transaction rollback-only. A retry in place would write into a
            # transaction that is then discarded. The exception propagates, so the outermost
            # handler, if any, re-runs the whole chain in a fresh UnitOfWork. The
            # check runs before `_invoke_in_uow` pushes its own UoW.
            nested = _uow_stack.top is not None

            version_cfg = _get_version_retry_config()
            transient_cfg = _get_transient_retry_config(instance)

            # With consume-side idempotency on, each attempt reads a
            # (message_id, handler) marker before it runs and writes it after, in
            # the same UnitOfWork as the handler's read-model write. A redelivered
            # event is then applied exactly once on a transactional provider. The
            # context resolves once, and the marker read and write run per attempt.
            #
            # ADR-0031 sets the rule "no repository access, no transaction". With
            # a DB-backed marker store, the marker read is a repository access. The
            # invocation then opens a session before the body runs. The contract
            # is about the invocation. It is not about the body.
            idempotency = resolve_dispatch_context(instance, fn, target_obj)

            if nested or (
                _version_retry_limit(version_cfg) == 0
                and transient_cfg["max_retries"] == 0
            ):
                return _invoke_in_uow(fn, instance, target_obj, idempotency)

            return _run_with_retries(
                fn, instance, target_obj, idempotency, version_cfg, transient_cfg
            )

        setattr(wrapper, "_target_cls", self._target_cls)
        setattr(wrapper, "_start", self._start)
        setattr(wrapper, "_correlate", self._correlate)
        setattr(wrapper, "_end", self._end)
        # The cast keeps the handler's message and result types. The wrapper takes
        # (instance, message) positionally only, so the parameter names are
        # dropped and a keyword call is an error. It returns ``None`` when
        # consume-side idempotency skips a redelivered message.
        return cast(Callable[[_Owner, _Message], _Result], wrapper)


class read:
    """Mark a handler method of a query handler.

    Unlike ``@handle``, it runs the method with no ``UnitOfWork``, because reads are
    stateless and must not cause side effects. It takes only ``target_cls``, because
    ``start``, ``correlate`` and ``end`` belong to process managers::

        @read(GetOrdersByCustomer)
        def get_by_customer(self, query): ...

    Args:
        target_cls: The query class the method handles.
    """

    def __init__(self, target_cls: type) -> None:
        self._target_cls = target_cls

    def __call__(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        """Return *fn* wrapped and marked with ``_target_cls`` for the handler map."""

        @functools.wraps(fn)
        def wrapper(instance: Any, target_obj: Any) -> Any:
            return fn(instance, target_obj)

        setattr(wrapper, "_target_cls", self._target_cls)
        return wrapper


def _tag_span_with_message_ids(span: Any) -> None:
    """Set the correlation and causation ids of the message in context on *span*."""
    msg = g.get("message_in_context")
    if msg is None or not hasattr(msg, "metadata") or not msg.metadata:
        return
    domain_meta = getattr(msg.metadata, "domain", None)
    if domain_meta is not None:
        if domain_meta.correlation_id:
            span.set_attribute("protean.correlation_id", domain_meta.correlation_id)
        if domain_meta.causation_id:
            span.set_attribute("protean.causation_id", domain_meta.causation_id)


def _record_handler_metrics(
    metrics: DomainMetrics,
    handler_name: str,
    handler_type: str,
    status: str,
    handler_start: float,
) -> None:
    """Count one handler invocation with *status* and record its duration.

    *handler_start* is a ``time.monotonic()`` reading.
    """
    duration_s = time.monotonic() - handler_start
    handler_attrs = {
        "handler_name": handler_name,
        "handler_type": handler_type,
        "status": status,
    }
    metrics.handler_invocations.add(1, handler_attrs)
    metrics.handler_duration.record(duration_s, handler_attrs)


class HandlerMixin:
    """Common handler behaviour of event handlers and command handlers."""

    # The concrete handler bases CommandHandler, EventHandler and QueryHandler set
    # ``element_type``. ``__init_subclass__`` gives each subclass
    # its own ``_handlers``.
    element_type: ClassVar[DomainObjects]
    _handlers: dict[Any, set[Callable[..., Any]]]

    @override
    def __init_subclass__(cls, **kwargs: Any) -> None:
        # `_handlers` maps each event or command to its handler methods. If
        # __init__ set it, the same collection object would be shared across all
        # subclasses. It is a plain dict, so a read for an unhandled type adds no
        # key that routing and validation would treat as registered. It is set
        # before ``super()``, where a class statement registers the class.
        cls._handlers = {}

        super().__init_subclass__(**kwargs)

    @classmethod
    def _handle(cls, item: Message | Command | Event | Query[Any]) -> Any:
        """Run the handler methods for *item*, a message, command, event or query.

        Falls back to the ``$any`` methods when no method handles the item's type.

        Returns:
            The return value of the handler method, for command and query handlers.

        Raises:
            IncorrectUsageError: A command or query handler has no method for
                *item*.
        """
        check_not_pending(cls)
        item = item.to_domain_object() if isinstance(item, Message) else item

        handlers = (
            cls._handlers.get(item.__class__.__type__)
            or cls._handlers.get("$any")
            or ()
        )

        handler_type = cls.element_type.value if cls.element_type else "unknown"

        tracer = current_domain.tracer if current_domain else None

        if tracer is None:
            return cls._dispatch_handlers(handlers, item)

        metrics = get_domain_metrics(current_domain)
        handler_start = time.monotonic()

        with tracer.start_as_current_span(
            "protean.handler.execute",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.handler.name", cls.__name__)
            span.set_attribute("protean.handler.type", handler_type)

            _tag_span_with_message_ids(span)

            try:
                result = cls._dispatch_handlers(handlers, item)
            except Exception as exc:
                set_span_error(span, exc)
                _record_handler_metrics(
                    metrics, cls.__name__, handler_type, "error", handler_start
                )
                raise

            _record_handler_metrics(
                metrics, cls.__name__, handler_type, "ok", handler_start
            )
            return result

    @classmethod
    def _dispatch_handlers(
        cls,
        handlers: Collection[Callable[..., Any]],
        item: Command | Event | Query[Any],
    ) -> Any:
        """Dispatch *item* to the registered handler methods.

        Command and query handlers resolve to at most one method. Its return value
        goes back to the caller.

        An event handler or projector can register several methods for the same
        item. Each one runs in its own ``UnitOfWork``, as ADR-0031 sets out. Every
        method runs even when an earlier one fails. Afterwards a single failure
        propagates unchanged, and several are raised together as an
        ``ExceptionGroup``. Returns ``None``.

        Two kinds of exception end dispatch where they are raised: an
        ``ExpectedVersionError``, and a ``BaseException`` that is not an
        ``Exception``, such as ``KeyboardInterrupt``. The methods after it do
        not run for this item. Failures gathered before it are attached to it
        as a note and logged.

        Raises:
            IncorrectUsageError: A command or query handler has no method for
                *item*.
        """
        _KIND_MAP = {
            DomainObjects.COMMAND_HANDLER: "command",
            DomainObjects.EVENT_HANDLER: "event",
            DomainObjects.QUERY_HANDLER: "query",
            DomainObjects.PROJECTOR: "projector",
        }
        kind = _KIND_MAP.get(cls.element_type, "unknown")

        if cls.element_type in (
            DomainObjects.COMMAND_HANDLER,
            DomainObjects.QUERY_HANDLER,
        ):
            handler_method = next(iter(handlers), None)
            if handler_method is None:
                raise IncorrectUsageError(
                    f"`{cls.__name__}` has no handler method for "
                    f"`{item.__class__.__name__}`"
                )
            with access_log_handler(kind, item, cls, handler_method.__name__):
                return handler_method(cls(), item)
        failures: list[Exception] = []
        for handler_method in handlers:
            try:
                with access_log_handler(kind, item, cls, handler_method.__name__):
                    handler_method(cls(), item)
            except ExpectedVersionError as exc:
                # Not collected. Under async a version conflict dooms the whole
                # message: it is redelivered and every sibling runs again, so
                # there is nothing to gain by carrying on. Under sync the
                # remaining methods are skipped for this event.
                _carry_discarded_failures(cls, item, failures, exc)
                raise
            # Catch `Exception` only, so an interrupt or a cancellation still stops
            # dispatch where it is raised.
            except Exception as exc:  # noqa: BLE001 - collected and re-raised below
                failures.append(exc)
            except BaseException as exc:
                _carry_discarded_failures(cls, item, failures, exc)
                raise

        if failures:
            if len(failures) == 1:
                # A single failure keeps its own type, so an `except` clause
                # written for that error still catches it.
                raise failures[0]
            raise ExceptionGroup(
                f"{cls.__name__}: {len(failures)} handler methods failed "
                f"handling {type(item).__name__}",
                failures,
            )

        return None

    @classmethod
    def handle_error(cls, exc: Exception, message: Message) -> None:
        """Handle an exception raised while the engine processed a message.

        Override it to add custom error handling, such as logging more detail
        or cleaning up. The engine logs the failure, calls this method, and
        then moves on to the next message. The default does nothing. An
        exception raised here is logged and not propagated, so it does not
        stop the engine.

        Args:
            exc: The exception raised during message handling. When several
                ``@handle`` methods on the same handler failed for one event,
                this is an ``ExceptionGroup`` holding one entry per failure,
                so code that matches on exception type has to look inside
                ``exc.exceptions``.
            message: The message being processed when the exception occurred.
        """
