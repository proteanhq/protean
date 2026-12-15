"""The conftest of the child project that ``tests/test_xdist_coverage.py`` runs.

The controller kills a worker 1 second after it asks the worker to exit, instead
of 10. The worker named in ``LINGERING_WORKER`` keeps running for 5 seconds
after its session, and writes ``lingered_to_the_end`` if it is not killed. The
worker named in ``UNMEASURED_WORKER`` sees no active coverage, as when coverage
never started in it.
"""

import os
import time
from pathlib import Path

import coverage
import xdist.workermanage

pytest_plugins = ["tests.xdist_coverage"]


def _worker_id(config):
    return getattr(config, "workerinput", {}).get("workerid")


def pytest_configure(config):
    worker = _worker_id(config)
    if worker is None:
        assert hasattr(xdist.workermanage.NodeManager, "EXIT_TIMEOUT")
        xdist.workermanage.NodeManager.EXIT_TIMEOUT = 1
    elif worker == os.environ.get("UNMEASURED_WORKER"):
        coverage.Coverage.current = staticmethod(lambda: None)


def pytest_unconfigure(config):
    worker = _worker_id(config)
    if worker is not None and worker == os.environ.get("LINGERING_WORKER"):
        time.sleep(5)
        Path("lingered_to_the_end").touch()
