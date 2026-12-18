"""Run the Protean Engine in several worker processes under one supervisor."""

import contextlib
import copy
import importlib.machinery
import logging
import logging.handlers
import math
import multiprocessing
import os
import queue
import re
import signal
import sys
import time
from multiprocessing.process import BaseProcess
from types import FrameType
from typing import Any, Optional, cast, override

from protean._deprecation import warn_from_registry
from protean.exceptions import NoDomainException
from protean.integrations.logging import ProteanRedactionFilter, _keep_record_context
from protean.utils.logging import (
    _PROTEAN_ROOT_FILTERS,
    _add_redaction_filter_if_uncovered,
    _build_processor_formatter,
    _build_shared_processors,
    _detect_env,
    _install_root_filter,
    _move_redaction_filter_last,
)

logger = logging.getLogger(__name__)

_SHUTDOWN_TIMEOUT_SECONDS = 30

# Slack added on top of the Engine's drain window when sizing a shutdown
# budget: the worker still has to cancel stragglers, close brokers and
# providers, and exit after the window elapses.
_DRAIN_MARGIN_SECONDS = 5

# Longest single ``Process.join`` wait. The join polls with a timeout in
# milliseconds held in a C int, so a timeout above about 2,147,483 seconds
# raises OverflowError. Longer budgets are waited out in pieces of this size.
_MAX_JOIN_SECONDS = 1_000_000

# The values the CLI's ``--log-level`` and ``--log-format`` flags accept.
_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_LOG_FORMATS = ("auto", "console", "json")


def _check_log_arguments(
    log_level: str | None, log_format: str | None
) -> tuple[str | None, str | None]:
    """Validate ``log_level`` and ``log_format`` the way the CLI flags are.

    An empty string counts as not given. The level is upper-cased.

    Raises:
        ValueError: If a value is not one the CLI flags accept.
    """
    level = log_level.upper() if log_level else None
    if level is not None and level not in _LOG_LEVELS:
        raise ValueError(
            f"Invalid log_level {log_level!r}. Choose from: {', '.join(_LOG_LEVELS)}"
        )
    fmt = log_format or None
    if fmt is not None and fmt not in _LOG_FORMATS:
        raise ValueError(
            f"Invalid log_format {log_format!r}. Choose from: {', '.join(_LOG_FORMATS)}"
        )
    return level, fmt


def _config_search_root(domain_path: str) -> str:
    """Return the directory to search for the project config.

    The result matches the worker's ``Domain.root_path`` as closely as possible
    without importing the domain. The parent then reads the same ``domain.toml``
    as the worker, even when the server starts from another working directory.
    When ``DOMAIN_ROOT_PATH`` is set, the result is its value. Otherwise the
    result is the directory of the domain module file, as ``_guess_caller_path``
    finds it. A dotted module name such as ``src.shop.domain`` is looked up on the
    worker's import search path. When nothing matches, the result is the working
    directory. Projects usually keep ``domain.toml`` there.
    """
    env_root = os.environ.get("DOMAIN_ROOT_PATH")
    if env_root:
        return env_root

    domain_path = os.environ.get("PROTEAN_DOMAIN") or domain_path
    # Drop a ":factory" suffix to keep the module or file path. The pattern does
    # not split a Windows drive letter or a URL scheme.
    path_part = re.split(r":(?![\\/])", domain_path, maxsplit=1)[0]
    candidate = os.path.realpath(path_part)
    if not os.path.splitext(candidate)[1] and os.path.isfile(candidate + ".py"):
        candidate += ".py"
    if candidate == os.path.realpath("."):
        candidate = _working_directory_domain_module(candidate)
    if os.path.isfile(candidate):
        return os.path.dirname(candidate)
    if os.path.isdir(candidate):
        return candidate

    module_dir = _module_directory(path_part)
    return module_dir if module_dir is not None else os.getcwd()


def _working_directory_domain_module(directory: str) -> str:
    """Return the domain module the worker loads for the path ".".

    Returns ``directory`` when there is no such module or the lookup is ambiguous.
    The worker's ``prepare_import`` swaps "." for the module that
    ``_find_domain_file`` picks. The domain's root path is that module's folder.
    """
    from protean.utils.domain_discovery import _find_domain_file  # noqa: PLC0415

    try:
        found = _find_domain_file(directory)
    except NoDomainException:
        # The worker reports the ambiguous lookup when it starts.
        return directory
    # The worker's Domain resolves symlinks in its module path, so a
    # symlinked `src/<package>` must point the search at the target folder.
    return os.path.realpath(found) if found else directory


def _module_directory(module_name: str) -> str | None:
    """Return the directory holding ``module_name``'s file, or ``None`` if not found.

    The search follows the worker's import. ``derive_domain`` puts the working
    directory first on ``sys.path`` and then imports the name. So the search
    covers the working directory and then ``sys.path``, which a spawned worker
    inherits with ``PYTHONPATH``. ``PathFinder`` locates each part without
    importing anything, so no package ``__init__`` runs in the parent.
    """
    search_path: list[str] | None = [os.getcwd(), *sys.path]
    spec = None
    for part in module_name.split("."):
        if search_path is None:
            return None  # The previous part is a module and has no submodules.
        # Look up the bare name: a dotted name makes a namespace spec resolve
        # its parent through ``sys.modules``, which this never populates.
        spec = importlib.machinery.PathFinder.find_spec(part, search_path)
        if spec is None:
            return None
        if spec.submodule_search_locations is None:
            search_path = None
        elif spec.origin is not None:
            search_path = list(spec.submodule_search_locations)
        else:
            # A namespace package: its portions are the matching directories
            # on the path it was found on.
            search_path = [
                os.path.join(entry, part)
                for entry in search_path
                if os.path.isdir(os.path.join(entry, part))
            ]

    if spec is None or not spec.origin or not os.path.isfile(spec.origin):
        return None
    return os.path.dirname(os.path.realpath(spec.origin))


def _join_within(process: BaseProcess, timeout: float) -> None:
    """Wait up to ``timeout`` seconds for ``process`` to exit.

    Splits the wait into joins of at most ``_MAX_JOIN_SECONDS`` each, so a
    long drain window is waited in full instead of overflowing the join.
    """
    deadline = time.monotonic() + timeout
    remaining = timeout
    while remaining > _MAX_JOIN_SECONDS:
        process.join(timeout=_MAX_JOIN_SECONDS)
        if not process.is_alive():
            return
        remaining = max(0.0, deadline - time.monotonic())
    process.join(timeout=remaining)


def _configured_drain_window(domain_path: str) -> float:
    """Return the worker Engine's ``[server].drain_timeout`` from the project config.

    The config search starts where the worker resolves its config (see
    ``_config_search_root``). Returns 0 when the config cannot be read, or when
    the value is not a finite positive number (a boolean counts as invalid).
    """
    from protean.domain.config import Config2  # noqa: PLC0415

    # Read the config file instead of deriving the domain: deriving would re-run
    # a factory-style ``domain_path`` in the parent, which the worker already
    # runs in the child. A bad config is reported by the worker when it starts.
    try:
        config = Config2.load_from_path(_config_search_root(domain_path))
        value = config.get("server", {}).get("drain_timeout", 0)
        if isinstance(value, bool):
            return 0.0
        window = float(value)
    except Exception:  # On a bad config, log the error and use the default budget.
        logger.debug(
            "Could not read server.drain_timeout from the project config; "
            "using the default termination budget",
            exc_info=True,
        )
        return 0.0

    return window if math.isfinite(window) and window > 0 else 0.0


def _termination_budget(domain_path: str, floor: float) -> float:
    """Return how long to wait for a worker to exit before killing it.

    The result is the configured ``[server].drain_timeout`` plus a margin. It is
    never less than ``floor``. The worker's Engine waits that window for in-flight
    handlers before it cancels them. With a flat budget, the supervisor would kill
    a worker mid-drain whenever the window is longer.
    """
    return max(
        float(floor), _configured_drain_window(domain_path) + _DRAIN_MARGIN_SECONDS
    )


class Supervisor:
    """Spawn Engine worker processes for a domain and monitor them.

    Each worker derives, initializes and runs its own Engine with its own event
    loop. Workers share no memory. Redis consumer groups split stream messages
    between workers. Database locks stop two outbox processors from handling the
    same row. Event-store subscriptions have no such cluster-wide ownership,
    so every worker reading a stream processes the same events.

    The supervisor starts workers with the ``spawn`` start method. It passes
    SIGINT and SIGTERM on to them. It logs a worker crash. It kills a worker that
    is still running when the shutdown timeout ends. With more than one worker, a
    ``QueueListener`` on the supervisor writes every worker's log records. Stdout
    writes above ``PIPE_BUF`` are not atomic, so long JSON records from separate
    processes would otherwise corrupt each other.

    Args:
        domain_path: A ``derive_domain``-compatible string that resolves to a
            Protean Domain, such as ``"identity.domain"``.
        num_workers: Number of worker processes to spawn.
        test_mode: If True, each worker Engine runs in test mode: a limited
            number of cycles, then exit.
        debug: Deprecated, removed in v0.20.0. ``True`` is the same as
            ``log_level="DEBUG"``, and an explicit ``log_level`` wins.
        acknowledge_event_store_risk: If True, skip the single-writer guard and
            spawn multiple workers even when the domain has event-store
            subscriptions, accepting that their events will be processed twice.
        log_level: Log level each worker passes to
            ``Domain.configure_logging()`` in place of ``[logging].level``.
        log_format: Log format each worker passes to
            ``Domain.configure_logging()`` in place of ``[logging].format``.
        log_config: A ``logging.config.dictConfig`` dict. Each worker applies it
            and skips ``Domain.configure_logging()``.

    Raises:
        ValueError: If ``num_workers`` is below 1, or ``log_level`` or
            ``log_format`` is not a value the CLI flags accept.

    Examples:
        The supervisor's own root handlers write the worker records, so configure
        logging first:

        ```python
        configure_logging(level="DEBUG")
        supervisor = Supervisor("my.domain", num_workers=4, log_level="DEBUG")
        supervisor.run()
        ```
    """

    def __init__(
        self,
        domain_path: str,
        num_workers: int,
        test_mode: bool = False,
        debug: bool = False,
        acknowledge_event_store_risk: bool = False,
        log_level: str | None = None,
        log_format: str | None = None,
        log_config: dict[str, Any] | None = None,
    ) -> None:
        if num_workers < 1:
            raise ValueError("num_workers must be >= 1")

        self.domain_path = domain_path
        self.num_workers = num_workers
        self.test_mode = test_mode
        log_level, log_format = _check_log_arguments(log_level, log_format)
        if debug:
            warn_from_registry("supervisor_debug", "Supervisor(debug=...)")
            if log_level is None:
                log_level = "DEBUG"
        self.acknowledge_event_store_risk = acknowledge_event_store_risk
        self.log_level = log_level
        self.log_format = log_format
        self.log_config = log_config

        self.workers: list[BaseProcess] = []
        self.exit_code: int = 0
        self._shutting_down: bool = False
        # Set in ``run()`` just before the workers spawn.
        self._shutdown_timeout: float | None = None

        # Set only in multi-worker mode. ``run()`` creates the queue from the
        # spawn context, so child processes can share it. The listener runs on
        # the supervisor and owns the real stream and file handlers.
        self._log_queue: multiprocessing.Queue[logging.LogRecord] | None = None
        self._queue_listener: logging.handlers.QueueListener | None = None

    def run(self) -> None:
        """Spawn workers and block until all have exited.

        Raises:
            ConfigurationError: If ``num_workers > 1`` and the domain has
                event-store subscriptions (unless
                ``acknowledge_event_store_risk`` is True).
        """
        # The guard also runs when the ``protean server`` CLI has already checked
        # the domain. On a refusal, the CLI stops before it builds a Supervisor.
        # When the CLI passes, the guard derives and initializes the domain a
        # second time. That costs little next to spawning workers. The guard keeps
        # a direct ``Supervisor(...).run()`` call, which skips the CLI, safe too.
        # It fails before any worker spawns.
        if self.num_workers > 1 and not self.acknowledge_event_store_risk:
            self._guard_event_store_single_writer()

        # ``fork`` breaks asyncio event loops, database connections and other
        # resources that are not fork-safe. Workers start with ``spawn`` on every
        # platform.
        ctx = multiprocessing.get_context("spawn")

        self._install_signal_handlers()

        logger.info(
            f"Starting Supervisor with {self.num_workers} worker(s) "
            f"for domain '{self.domain_path}'"
        )

        if self.num_workers > 1:
            self._log_queue = ctx.Queue(-1)
            self._queue_listener = _build_queue_listener(self._log_queue)
            self._queue_listener.start()

        # Bind the shutdown budget to the config as it stands now. The workers
        # read the same config at their own startup, so the two match.
        self._shutdown_timeout = _termination_budget(
            self.domain_path, _SHUTDOWN_TIMEOUT_SECONDS
        )

        # A signal can arrive once the handlers are installed. Spawning stops
        # then, because the handler has already run.
        for worker_id in range(self.num_workers):
            if self._shutting_down:
                break
            process = ctx.Process(
                target=_worker_entry,
                args=(
                    self.domain_path,
                    self.test_mode,
                    worker_id,
                    self._log_queue,
                ),
                kwargs={
                    "log_level": self.log_level,
                    "log_format": self.log_format,
                    "log_config": self.log_config,
                },
                name=f"protean-worker-{worker_id}",
            )
            process.start()
            self.workers.append(process)
            logger.info(f"Started worker {worker_id} (PID {process.pid})")

        # The handler only stops the workers that existed when it ran. Stop
        # any worker spawned after that.
        if self._shutting_down:
            self._shutdown_workers()

        try:
            self._monitor()
        finally:
            # Drain and stop the listener so any buffered records are flushed
            # before the supervisor exits.
            if self._queue_listener is not None:
                try:
                    self._queue_listener.stop()
                # Log an error from stopping the listener. Raising it here would
                # replace the monitor's own exit.
                except Exception:
                    logger.exception("supervisor.queue_listener_stop_failed")
                self._queue_listener = None

    def _guard_event_store_single_writer(self) -> None:
        """Refuse multi-worker startup when a handler uses an event-store subscription.

        Derives and initializes the domain in this process to resolve the
        subscription types. If the domain cannot be derived or initialized, the
        guard returns without raising and each worker reports the failure.

        Raises:
            ConfigurationError: If the domain has event-store subscriptions.
        """
        from protean.exceptions import ConfigurationError  # noqa: PLC0415
        from protean.server.subscription import (  # noqa: PLC0415
            event_store_multi_worker_error,
            event_store_subscription_handlers,
        )
        from protean.utils.domain_discovery import derive_domain  # noqa: PLC0415

        try:
            domain = derive_domain(self.domain_path)
            if domain is None:
                # The workers report the real error when they derive the domain.
                return
            domain.init()
            try:
                offenders = event_store_subscription_handlers(domain)
            finally:
                # Only the workers hold live connections for long, so close the
                # parent's.
                domain._close_adapters()
        except Exception:
            logger.debug(
                "Event-store single-writer guard skipped: domain '%s' could not "
                "be initialized; deferring to workers",
                self.domain_path,
                exc_info=True,
            )
            return

        if offenders:
            raise ConfigurationError(
                event_store_multi_worker_error(offenders, self.num_workers)
            )

    def _install_signal_handlers(self) -> None:
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)
        # Windows has no SIGHUP.
        with contextlib.suppress(OSError, AttributeError):
            signal.signal(signal.SIGHUP, self._handle_signal)

    def _handle_signal(self, signum: int, frame: FrameType | None) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True

        sig_name = signal.Signals(signum).name
        logger.info(f"Supervisor received {sig_name}, shutting down workers...")
        self._shutdown_workers()

    def _monitor(self) -> None:
        """Wait until all workers have stopped.

        Logs each worker that crashes.
        """
        try:
            while self.workers and not self._shutting_down:
                _reap_exited_workers(self)
                time.sleep(0.5)
        except KeyboardInterrupt:
            if not self._shutting_down:
                self._shutting_down = True
                self._shutdown_workers()

        for worker in list(self.workers):
            worker.join(timeout=5)
            self.workers.remove(worker)

    def _shutdown_workers(self) -> None:
        """Send SIGTERM to all workers, wait with timeout, then SIGKILL.

        The timeout is the workers' ``[server].drain_timeout`` plus a margin,
        never less than ``_SHUTDOWN_TIMEOUT_SECONDS``.
        """
        for worker in self.workers:
            if worker.is_alive() and worker.pid:
                with contextlib.suppress(ProcessLookupError, OSError):
                    os.kill(worker.pid, signal.SIGTERM)

        # Before the workers spawn, no budget is set, so read the config again.
        timeout = self._shutdown_timeout
        if timeout is None:
            timeout = _termination_budget(self.domain_path, _SHUTDOWN_TIMEOUT_SECONDS)

        # Workers drain in parallel, so they share one deadline.
        deadline = time.monotonic() + timeout
        for worker in list(self.workers):
            _join_within(worker, max(0.0, deadline - time.monotonic()))
            if worker.is_alive():
                logger.warning(
                    "Worker %s did not stop within %gs timeout, killing",
                    worker.name,
                    timeout,
                )
                worker.kill()
                worker.join(timeout=5)
            self.workers.remove(worker)

        logger.info("All workers have been shut down")


def _reap_exited_workers(supervisor: Supervisor) -> None:
    """Join and remove each worker that has exited, and log how it exited.

    A worker that exits with a non-zero code before shutdown starts sets the
    supervisor's exit code to 1.
    """
    for worker in list(supervisor.workers):
        if not worker.is_alive():
            worker.join(timeout=1)
            supervisor.workers.remove(worker)
            if worker.exitcode != 0 and not supervisor._shutting_down:
                logger.error(
                    f"Worker {worker.name} (PID {worker.pid}) "
                    f"exited with code {worker.exitcode}"
                )
                supervisor.exit_code = 1
            else:
                logger.info(f"Worker {worker.name} exited cleanly")


def _log_overrides(log_level: str | None, log_format: str | None) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    if log_level is not None:
        overrides["level"] = log_level
    if log_format is not None:
        overrides["format"] = log_format
    return overrides


def _build_queue_listener(
    queue: "multiprocessing.Queue[logging.LogRecord]",
) -> logging.handlers.QueueListener:
    """Return a ``QueueListener`` that writes worker records through the root handlers.

    The listener copies the root logger's current handlers, so worker records use
    the supervisor's formatters. When the root has no handlers, the listener uses
    a stdout ``StreamHandler`` at INFO with a ``ProcessorFormatter``, so worker
    logs stay visible and a ``get_logger()`` event renders as a log line.
    """
    root = logging.getLogger()
    handlers = list(root.handlers)
    if not handlers:
        fallback = logging.StreamHandler(sys.stdout)
        fallback.setLevel(logging.INFO)
        fallback.setFormatter(
            _build_processor_formatter(
                _detect_env(), "auto", _build_shared_processors()
            )
        )
        handlers = [fallback]
    return _WorkerRecordListener(queue, *handlers, respect_handler_level=True)


class _WorkerRecordListener(logging.handlers.QueueListener):
    """A ``QueueListener`` that keeps the correlation and trace ids on worker records.

    The supervisor's handlers carry ``ProteanCorrelationFilter`` and, with
    telemetry on, ``OTelTraceContextFilter``. The listener thread has no domain
    context and no active span. Those filters would then overwrite the worker's
    ``correlation_id``, ``causation_id`` and trace ids with empty values. The
    listener sets a context flag that makes those filters keep the ids already on
    the record.
    """

    @override
    def dequeue(self, block: bool) -> Any:
        try:
            return super().dequeue(block)
        except (queue.Empty, EOFError, OSError):
            raise
        except Exception as exc:  # noqa: BLE001 - unpickling can raise any type
            # A record that fails to unpickle would end the listener thread, and
            # every later worker record would be lost.
            return logging.makeLogRecord(
                {
                    "name": __name__,
                    "levelno": logging.ERROR,
                    "levelname": "ERROR",
                    "msg": "A worker log record could not be read: %r",
                    "args": (exc,),
                }
            )

    @override
    def handle(self, record: logging.LogRecord) -> None:
        token = _keep_record_context.set(True)
        try:
            super().handle(record)
        finally:
            _keep_record_context.reset(token)


class _WorkerQueueHandler(logging.handlers.QueueHandler):
    """A ``QueueHandler`` that sends a ``get_logger()`` event dict unrendered.

    The supervisor's ``ProcessorFormatter`` then renders the event once. A
    ``logging.getLogger()`` record gets the stock ``prepare()``.
    """

    @override
    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        # wrap_for_formatter sets _logger and _name, and leaves the event dict in
        # msg. The stock prepare() would format msg to a string and keep those
        # attributes, and ProcessorFormatter would then call .copy() on the string.
        event_dict = record.msg
        if not (hasattr(record, "_logger") and isinstance(event_dict, dict)):
            return cast(logging.LogRecord, super().prepare(record))
        record = copy.copy(record)
        record.msg = _transport_safe(event_dict)
        record.args = None
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return record


# Deep enough for the nested values a log call carries. Below this depth a value
# becomes its ``repr()``.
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


def _transport_safe(value: Any, depth: int = 0) -> Any:
    """Return *value* built only from types that the supervisor can always unpickle.

    A ``dict``, ``list`` or ``tuple`` keeps its structure. ``None`` and a
    ``str``, ``int``, ``float``, ``bool`` or ``bytes`` leaf stays a value of that
    builtin type. Any other key or leaf becomes its ``repr()``, as the JSON and
    console renderers would write it.
    """
    # The worker can import a class that the supervisor cannot, such as one from
    # a path that domain discovery added to the worker's sys.path. The supervisor
    # would then fail to unpickle the record and lose the event.
    if value is None:
        return None
    for leaf_type, convert in _TRANSPORT_LEAF_TYPES:
        if isinstance(value, leaf_type):
            return convert(value)
    if depth < _TRANSPORT_MAX_DEPTH:
        if isinstance(value, dict):
            return {
                _transport_safe(key, depth + 1): _transport_safe(item, depth + 1)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            items = [_transport_safe(item, depth + 1) for item in value]
            return items if isinstance(value, list) else tuple(items)
    return _safe_repr(value)


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # noqa: BLE001 - a user __repr__ can raise any type
        return f"<unrepresentable {type(value).__qualname__}>"


def _install_worker_log_queue(
    queue: "multiprocessing.Queue[logging.LogRecord]",
) -> None:
    """Make a ``QueueHandler`` the only root handler of this worker.

    :func:`_worker_entry` calls it after ``configure_logging()``. The
    ``QueueHandler`` sends every record to the supervisor's listener. The Protean
    filters on the root logger stay there. They are the correlation, trace-context
    and redaction filters. Each also goes on the ``QueueHandler``, so a record
    from a child logger passes through them in the worker, where the domain
    context is active.

    The root logger and its old handlers can hold redaction filters with
    different keys, for example after ``configure_logging()`` ran twice. The
    ``QueueHandler`` gets every redaction filter whose keys it does not already
    mask. It then masks the union of their keys. On the ``QueueHandler``, the
    redaction filter runs after the correlation and trace-context filters.
    """
    root = logging.getLogger()
    # Collected before the swap: once the old handlers are removed, the keys
    # only they held are gone.
    redaction_filters = [
        f
        for target in (root, *root.handlers)
        for f in target.filters
        if isinstance(f, ProteanRedactionFilter)
    ]
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    queue_handler = _WorkerQueueHandler(queue)
    root.addHandler(queue_handler)
    for filter_ in list(root.filters):
        if isinstance(filter_, _PROTEAN_ROOT_FILTERS):
            _install_root_filter(filter_)
    for filter_ in redaction_filters:
        _add_redaction_filter_if_uncovered(queue_handler, filter_)
    _move_redaction_filter_last()


# Defined at module level so the ``spawn`` start method can pickle it.
def _worker_entry(
    domain_path: str,
    test_mode: bool,
    worker_id: int,
    log_queue: Optional["multiprocessing.Queue[logging.LogRecord]"] = None,
    *,
    log_level: str | None = None,
    log_format: str | None = None,
    log_config: dict[str, Any] | None = None,
) -> None:
    """Run one worker process: derive and initialize the domain, then run an Engine.

    Exits the process with the Engine's exit code, or with 1 when the domain
    cannot be derived or the worker fails.

    Args:
        domain_path: A ``derive_domain``-compatible string.
        test_mode: Run the Engine in test mode: limited cycles, then exit.
        worker_id: Identifier of this worker in log lines.
        log_queue: Queue that forwards log records to the supervisor's
            ``QueueListener``. When ``None``, in single-worker mode, the worker
            uses direct handlers from ``configure_logging()``.
        log_level: Passed to ``Domain.configure_logging()`` in place of
            ``[logging].level``, as the CLI's ``--log-level`` does. Also the
            level of the bootstrap logging before the domain loads.
        log_format: Passed to ``Domain.configure_logging()`` in place of
            ``[logging].format``, as the CLI's ``--log-format`` does. Also the
            format of the bootstrap logging before the domain loads.
        log_config: A ``dictConfig`` dict, as the CLI's ``--log-config``
            loads. When given, the worker applies it and skips
            ``Domain.configure_logging()``.
    """
    from protean.server.engine import Engine  # noqa: PLC0415
    from protean.utils.domain_discovery import derive_domain  # noqa: PLC0415
    from protean.utils.logging import configure_logging  # noqa: PLC0415

    # A dictConfig from ``--log-config`` replaces ``[logging]`` entirely. The
    # parent process does the same. The worker applies it before its own logger
    # exists, so ``disable_existing_loggers`` cannot silence that logger. No
    # bootstrap handler then stays on the root beside it.
    # Without a dictConfig, the worker bootstraps logging the way the parent's CLI
    # callback and ``server`` command do. Derive and init errors then reach output
    # at the parent's level and format. With a level or format flag, the parent
    # calls ``configure_logging`` with only those flags. An unset level then
    # resolves through ``PROTEAN_LOG_LEVEL`` and then the ``PROTEAN_ENV`` map.
    # With no flag, the worker uses ``PROTEAN_LOG_LEVEL`` or INFO, as the parent
    # does. Below, the domain's own configuration replaces this bootstrap. It
    # carries ``[logging].redact`` and per-logger overrides.
    if log_config is not None:
        configure_logging(dict_config=log_config)
    elif log_level is None and log_format is None:
        configure_logging(level=os.getenv("PROTEAN_LOG_LEVEL", "INFO"))
    else:
        configure_logging(**_log_overrides(log_level, log_format))

    worker_logger = logging.getLogger(f"protean.server.worker-{worker_id}")
    worker_logger.info(f"Worker {worker_id} (PID {os.getpid()}) starting...")

    try:
        domain = derive_domain(domain_path)
        if domain is None:
            worker_logger.error(
                f"Worker {worker_id}: Failed to derive domain from '{domain_path}'"
            )
            sys.exit(1)

        # The domain's logging config sets the redact list and per-logger levels.
        # When ``telemetry.enabled`` is True, it also adds the OTel trace context
        # filter. The worker applies it before installing the QueueHandler. The
        # worker then knows which handlers the listener should mirror. It can
        # also copy the filters the config adds to the root onto the QueueHandler.
        if log_config is None:
            domain.configure_logging(**_log_overrides(log_level, log_format))

        # In multi-worker mode, the worker swaps its handlers for a QueueHandler
        # that sends records to the supervisor's listener. The swap comes after
        # ``domain.configure_logging`` so that it replaces the domain's handlers.
        # Done earlier, it would replace the bootstrap ones.
        if log_queue is not None:
            _install_worker_log_queue(log_queue)

        domain.init()

        with domain.domain_context():
            engine = Engine(domain, test_mode=test_mode)
            engine.run()

        sys.exit(engine.exit_code)
    except Exception:  # Log any worker crash and exit with code 1.
        worker_logger.exception(f"Worker {worker_id} failed")
        sys.exit(1)
