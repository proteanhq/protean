"""Pytest plugin that pytest registers through the ``pytest11`` entry point.

The plugin sets ``PROTEAN_ENV`` before pytest loads the initial ``conftest.py``
files, so a ``Domain`` built when a conftest or a test module is imported
applies the matching ``domain.toml`` environment overlay. It also registers the
standard test-category markers.
"""

import argparse
import os
from collections.abc import Sequence
from typing import Any, override

import pytest

from protean.domain.helpers import ENV_PINNED_VAR

_ENV_PINNED = pytest.StashKey[bool]()


class _ProteanEnvAction(argparse.Action):
    """Store ``--protean-env`` and record whether the user passed a non-blank value.

    The option's value alone cannot tell ``--protean-env=test`` from the default.
    """

    @override
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[Any] | None,
        option_string: str | None = None,
    ) -> None:
        value = str(values or "").strip()
        setattr(namespace, self.dest, value)
        namespace.protean_env_passed = bool(value)


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add Protean's command-line options to pytest."""
    parser.addoption(
        "--protean-env",
        action=_ProteanEnvAction,
        default="test",
        help=(
            "Protean environment overlay to activate (sets PROTEAN_ENV). "
            "Overrides a PROTEAN_ENV set in the shell."
        ),
    )
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        default=False,
        help="Regenerate all assert_snapshot() reference files",
    )


def _apply_protean_env(config: pytest.Config, options: argparse.Namespace) -> None:
    """Set ``PROTEAN_ENV`` from the option, then the shell, then ``test``.

    In the pytest run that ``protean verify`` starts, the option does not replace a
    ``PROTEAN_ENV`` that is set.
    """
    # Removing the variable keeps the pin out of a pytest run that a test starts.
    # That run still has to use its own option.
    pinned = os.environ.pop(ENV_PINNED_VAR, None) is not None
    if getattr(options, "protean_env_passed", False) and not pinned:
        os.environ["PROTEAN_ENV"] = options.protean_env
    else:
        os.environ.setdefault("PROTEAN_ENV", "test")
    config.stash[_ENV_PINNED] = pinned


def pytest_load_initial_conftests(early_config: pytest.Config) -> None:
    """Set ``PROTEAN_ENV`` before pytest imports the initial ``conftest.py`` files.

    A ``Domain`` applies its environment overlay when it is built, and a
    ``conftest.py`` often imports the domain at module level.
    """
    _apply_protean_env(early_config, early_config.known_args_namespace)


def pytest_configure(config: pytest.Config) -> None:
    """Prepare the pytest run for Protean before test collection."""
    # Applying the option a second time would undo a ``PROTEAN_ENV`` that a
    # ``conftest.py`` assigned. The first time is here only for a plugin that a
    # ``conftest.py`` registers through ``pytest_plugins``, because pytest does
    # not call ``pytest_load_initial_conftests`` on it.
    if _ENV_PINNED not in config.stash:
        _apply_protean_env(config, config.option)
    # The workers of pytest-xdist inherit this environment and need the pin too. The
    # process that starts them runs no tests, but a pytest run that one of its hooks
    # starts inherits the pin. In a worker, ``dist`` is "no".
    if config.stash[_ENV_PINNED] and config.getoption("dist", default="no") != "no":
        os.environ[ENV_PINNED_VAR] = "1"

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
