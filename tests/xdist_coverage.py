"""Save each pytest-xdist worker's coverage data before the worker reports finished.

Coverage writes a subprocess's data when the process exits. pytest-xdist kills a
worker that has not exited 10 seconds after the controller asks it to exit, and
a killed worker's data is lost while the run still passes. Each worker here
saves its data at the end of its session, before it reports finished. When the
controller runs under coverage, it fails a passing run if any worker reports no
saved data.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import coverage
import pytest

if TYPE_CHECKING:
    from xdist.workermanage import WorkerController

_SAVED_KEY = "protean_coverage_saved"

# The ids of the workers that saved no coverage data. Present only on a controller
# that runs under coverage.
_missing_workers = pytest.StashKey[set[str]]()


def _is_worker(config: pytest.Config) -> bool:
    return hasattr(config, "workerinput")


def pytest_configure(config: pytest.Config) -> None:
    if not _is_worker(config) and coverage.Coverage.current() is not None:
        config.stash[_missing_workers] = set()


# trylast: session fixtures tear down in an earlier sessionfinish hook, and their
# lines belong in the saved data.
@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    config = session.config
    if _is_worker(config):
        _save_worker_data(config)
    elif (
        config.stash.get(_missing_workers, None)
        and session.exitstatus == pytest.ExitCode.OK
    ):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _save_worker_data(config: pytest.Config) -> None:
    cov = coverage.Coverage.current()
    if cov is None:
        return
    cov.save()
    config.workeroutput[_SAVED_KEY] = True


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: WorkerController) -> None:
    missing = node.config.stash.get(_missing_workers, None)
    if missing is None:
        return
    if _SAVED_KEY not in getattr(node, "workeroutput", {}):
        missing.add(node.gateway.id)


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    missing = config.stash.get(_missing_workers, None)
    if missing:
        terminalreporter.write_line(
            "pytest-xdist workers saved no coverage data: "
            + ", ".join(sorted(missing)),
            red=True,
        )
