"""Pytest plugin that pytest registers through the ``pytest11`` entry point.

The plugin sets ``PROTEAN_ENV`` before test collection, so a ``Domain`` built at
import time applies the matching ``domain.toml`` environment overlay. It also
registers the standard test-category markers.
"""

import os

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add Protean's command-line options to pytest."""
    parser.addoption(
        "--protean-env",
        action="store",
        default="test",
        help="Protean environment overlay to activate (maps to PROTEAN_ENV)",
    )
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        default=False,
        help="Regenerate all assert_snapshot() reference files",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Prepare the pytest run for Protean before test collection.

    Test files import aggregates and commands, which import the ``Domain``, at
    collection time. The ``Domain`` reads ``domain.toml`` and applies its
    environment overlay when it is built. So ``PROTEAN_ENV`` has to be set before
    any domain module is imported.
    """
    env: str = config.getoption("--protean-env", default="test") or "test"
    os.environ.setdefault("PROTEAN_ENV", env)

    if config.getoption("--update-snapshots", default=False):
        import protean.testing as _testing  # noqa: PLC0415

        _testing._update_snapshots = True

    # ``--strict-markers`` rejects a marker that nobody registered.
    config.addinivalue_line("markers", "domain: pure domain logic tests (no DB)")
    config.addinivalue_line("markers", "application: command handler tests (with DB)")
    config.addinivalue_line(
        "markers", "integration: cross-domain event/projection tests"
    )
    config.addinivalue_line("markers", "slow: slow-running tests")
    config.addinivalue_line("markers", "bdd: behavior-driven tests")
