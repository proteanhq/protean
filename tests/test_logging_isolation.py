import logging
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import structlog

from protean.domain import Domain
from protean.integrations.logging import ProteanRedactionFilter
from tests.logging_isolation import LoggingSnapshot
from tests.shared import init_without_logging

pytestmark = pytest.mark.no_test_domain


def _name() -> str:
    return f"tests.logging_isolation.{uuid4().hex}"


def test_a_level_set_on_an_existing_logger_is_put_back():
    logger = logging.getLogger(_name())
    logger.setLevel(logging.INFO)
    snapshot = LoggingSnapshot.take()

    logger.setLevel(logging.ERROR)
    snapshot.restore()

    assert logger.level == logging.INFO


def test_a_logger_created_during_the_test_gets_the_defaults():
    snapshot = LoggingSnapshot.take()

    logger = logging.getLogger(_name())
    logger.setLevel(logging.ERROR)
    logger.propagate = False
    logger.addHandler(logging.StreamHandler())
    snapshot.restore()

    assert logger.level == logging.NOTSET
    assert logger.propagate is True
    assert logger.handlers == []


def test_a_new_logger_keeps_the_null_handler_a_library_adds_on_import():
    snapshot = LoggingSnapshot.take()

    logger = logging.getLogger(_name())
    null_handler = logging.NullHandler()
    logger.addHandler(null_handler)
    snapshot.restore()

    assert logger.handlers == [null_handler]


def test_a_file_handler_left_behind_is_closed(tmp_path):
    snapshot = LoggingSnapshot.take()

    handler = logging.FileHandler(tmp_path / "app.log")
    logging.getLogger().addHandler(handler)
    snapshot.restore()

    assert handler not in logging.getLogger().handlers
    assert handler.stream is None


def test_a_handler_attached_before_the_snapshot_stays_open(tmp_path):
    logger = logging.getLogger(_name())
    handler = logging.FileHandler(tmp_path / "app.log")
    logger.addHandler(handler)
    try:
        snapshot = LoggingSnapshot.take()
        logger.removeHandler(handler)
        snapshot.restore()

        assert logger.handlers == [handler]
        assert handler.stream is not None
    finally:
        logger.removeHandler(handler)
        handler.close()


def test_an_in_place_change_to_the_structlog_processors_is_undone():
    processors = structlog.get_config()["processors"]
    before = list(processors)
    snapshot = LoggingSnapshot.take()

    processors.append(lambda logger, method, event: event)
    snapshot.restore()

    assert structlog.get_config()["processors"] == before


def test_logging_disable_is_put_back():
    snapshot = LoggingSnapshot.take()

    logging.disable(logging.CRITICAL)
    snapshot.restore()

    assert logging.Logger.manager.disable == logging.NOTSET


def test_a_filter_added_to_a_kept_root_handler_is_removed():
    root = logging.getLogger()
    handler = logging.NullHandler()
    root.addHandler(handler)
    try:
        snapshot = LoggingSnapshot.take()

        handler.addFilter(logging.Filter("added"))
        snapshot.restore()

        assert handler in root.handlers
        assert handler.filters == []
    finally:
        root.removeHandler(handler)


def test_a_filter_added_to_pytest_capture_handler_is_removed(caplog):
    root = logging.getLogger()
    assert caplog.handler in root.handlers
    saved = list(caplog.handler.filters)
    snapshot = LoggingSnapshot.take()

    caplog.handler.addFilter(logging.Filter("added"))
    snapshot.restore()

    assert caplog.handler in root.handlers
    assert caplog.handler.filters == saved


def test_logging_is_unconfigured_when_a_test_starts():
    # Each test's logging snapshot would keep what a module configured at import.
    filters = logging.getLogger().filters

    assert not any(isinstance(f, ProteanRedactionFilter) for f in filters)
    assert logging.getLogger("protean.server.engine").level == logging.NOTSET


@pytest.mark.parametrize(
    "path",
    [
        "tests/serialization/test_regression_cases.py",
        "tests/verification/test_replay_determinism.py",
    ],
)
def test_loading_a_suite_that_initializes_its_domain_leaves_logging_alone(path):
    """The child pytest loads the suite's conftest before any root handler exists."""
    env = {k: v for k, v in os.environ.items() if k != "PROTEAN_NO_AUTO_LOGGING"}
    check = test_logging_is_unconfigured_when_a_test_starts.__name__

    result = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-p", "no:randomly"),
            *(path, f"{__file__}::{check}", "-k", check),
        ],
        cwd=Path(__file__).parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 0, result.stdout
    assert "1 passed" in result.stdout


def test_init_without_logging_skips_logging_configuration(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.delenv("PROTEAN_NO_AUTO_LOGGING", raising=False)
    filters = list(root.filters)
    domain = Domain(name="Quiet")

    init_without_logging(domain)

    assert root.handlers == []
    assert root.filters == filters
    assert "PROTEAN_NO_AUTO_LOGGING" not in os.environ
