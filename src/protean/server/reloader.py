"""Development reloader that restarts the Engine worker when Python source files change."""

from __future__ import annotations

import contextlib
import logging
import multiprocessing
import os
import signal
import threading
from collections.abc import Sequence
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any

from watchfiles import PythonFilter, watch

from protean._deprecation import warn_from_registry
from protean.server.supervisor import (
    _check_log_arguments,
    _config_search_root,
    _join_within,
    _termination_budget,
    _worker_entry,
)

logger = logging.getLogger(__name__)

_SHUTDOWN_TIMEOUT_SECONDS = 10

# ``.protean/`` holds generated IR caches. A regenerated cache must not trigger a reload.
_EXTRA_IGNORE_DIRS: tuple[str, ...] = (".protean",)


class Reloader:
    """Outer process that runs one Engine worker and replaces it when a Python source file changes.

    The reloader ignores the paths that ``watchfiles.PythonFilter`` ignores, and
    the ``.protean/`` IR cache. It exits when it receives ``SIGINT`` or ``SIGTERM``.

    Args:
        domain_path: Import path of the domain in the form ``derive_domain``
            accepts, such as ``"identity.domain"``.
        reload_dirs: Directories to watch. Defaults to the current working
            directory.
        test_mode: Run the worker in test mode, which runs a limited number of
            cycles and exits.
        debug: Deprecated, removed in v0.20.0. ``True`` is the same as
            ``log_level="DEBUG"``. An explicit ``log_level`` wins.
        log_level: Log level the inner worker passes to
            ``Domain.configure_logging()`` in place of ``[logging].level``.
        log_format: Log format the inner worker passes to
            ``Domain.configure_logging()`` in place of ``[logging].format``.
        log_config: A ``logging.config.dictConfig`` dict. The inner worker
            applies it and skips ``Domain.configure_logging()``.

    Raises:
        ValueError: If *log_level* or *log_format* is not a value the
            ``protean server`` flags accept.
    """

    def __init__(
        self,
        domain_path: str,
        reload_dirs: Sequence[str | Path] | None = None,
        test_mode: bool = False,
        debug: bool = False,
        log_level: str | None = None,
        log_format: str | None = None,
        log_config: dict[str, Any] | None = None,
    ) -> None:
        log_level, log_format = _check_log_arguments(log_level, log_format)
        if debug:
            warn_from_registry("reloader_debug", "Reloader(debug=...)")
            if log_level is None:
                log_level = "DEBUG"
        self.domain_path = domain_path
        self.test_mode = test_mode
        self.log_level = log_level
        self.log_format = log_format
        self.log_config = log_config

        resolved = list(reload_dirs) if reload_dirs else [Path.cwd()]
        self.reload_dirs: list[Path] = [Path(d).resolve() for d in resolved]

        self.exit_code: int = 0
        self.should_exit: threading.Event = threading.Event()
        self.process: BaseProcess | None = None
        self._ctx = multiprocessing.get_context("spawn")
        self._shutting_down: bool = False
        self._stop_timeout: float | None = None

    def run(self) -> None:
        """Start the Engine worker, replace it on each source change, and block until a signal stops the reloader."""
        self._install_signal_handlers()

        dir_list = ", ".join(str(d) for d in self.reload_dirs)
        startup_msg = f"Started reloader process [{os.getpid()}] watching {dir_list}"
        logger.info(startup_msg)
        print(startup_msg)

        self._start_process()

        watch_filter = PythonFilter()
        watch_filter.ignore_dirs = tuple(watch_filter.ignore_dirs) + _EXTRA_IGNORE_DIRS

        try:
            for changes in watch(
                *self.reload_dirs,
                watch_filter=watch_filter,
                stop_event=self.should_exit,
                yield_on_timeout=True,
                raise_interrupt=False,
                ignore_permission_denied=True,
            ):
                if self.should_exit.is_set():
                    break
                if not changes:
                    continue

                paths = sorted({path for _change, path in changes})
                pretty = ", ".join(_display_path(p) for p in paths)
                reload_msg = f"Detected change in {pretty}, restarting..."
                logger.info(reload_msg)
                print(reload_msg)

                self._restart_process()
        finally:
            self._shutdown()

    def _start_process(self) -> None:
        # The reloader reads the budget from the config before it spawns the
        # worker, and binds it to this worker. The worker reads the same config at
        # its own startup, so the budget matches its drain window. A later
        # ``domain.toml`` edit leaves the bound budget unchanged. Reading the file
        # has no domain side effect.
        self._stop_timeout = self._termination_timeout()

        process = self._ctx.Process(
            target=_worker_entry,
            args=(self.domain_path, self.test_mode, 0, None),
            kwargs={
                "log_level": self.log_level,
                "log_format": self.log_format,
                "log_config": self.log_config,
            },
            name="protean-reload-worker",
        )
        process.start()
        self.process = process
        logger.info("Started Engine worker (PID %s)", process.pid)

    def _config_search_root(self) -> str:
        return _config_search_root(self.domain_path)

    def _termination_timeout(self) -> float:
        """Return the seconds to wait for a worker to exit before killing it.

        The budget is the configured drain window plus a margin, and never less
        than ``_SHUTDOWN_TIMEOUT_SECONDS``. Each call reads the config again. A
        cached budget would join the next worker with a stale window and could
        kill it before its drain ends.
        """
        return _termination_budget(self.domain_path, _SHUTDOWN_TIMEOUT_SECONDS)

    def _stop_process(self) -> None:
        process = self.process
        if process is None:
            return

        if process.is_alive() and process.pid:
            with contextlib.suppress(ProcessLookupError, OSError):
                os.kill(process.pid, signal.SIGTERM)

        # A config edit does not change the drain window of a running worker.
        # ``_join_within`` therefore waits for the timeout that ``_start_process``
        # bound. A process that ``_start_process`` did not spawn has no bound
        # timeout, and the fallback reads the config again.
        timeout = self._stop_timeout
        if timeout is None:
            timeout = self._termination_timeout()
        _join_within(process, timeout)
        if process.is_alive():
            logger.warning(
                "Engine worker did not stop within %gs timeout, killing",
                timeout,
            )
            process.kill()
            process.join(timeout=5)

        if process.exitcode is not None and process.exitcode != 0:
            # The CLI exits with this code, so a crashing worker stays visible.
            self.exit_code = process.exitcode

        self.process = None

    def _restart_process(self) -> None:
        self._stop_process()
        if self.should_exit.is_set():
            return
        # A crash of the previous worker must not set the exit code of a run
        # whose restart succeeds. ``_shutdown`` captures a crash during shutdown.
        self.exit_code = 0
        self._start_process()

    def _install_signal_handlers(self) -> None:
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)
        # SIGHUP is unavailable on non-POSIX platforms.
        with contextlib.suppress(OSError, AttributeError):
            signal.signal(signal.SIGHUP, self._handle_signal)

    def _handle_signal(self, signum: int, frame: object) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        sig_name = signal.Signals(signum).name
        logger.info("Reloader received %s, shutting down", sig_name)
        self.should_exit.set()

    def _shutdown(self) -> None:
        logger.info("Stopping reloader process [%d]", os.getpid())
        self._stop_process()


def _display_path(path: str) -> str:
    try:
        return f"'{Path(path).relative_to(Path.cwd())}'"
    except ValueError:
        return f"'{path}'"
