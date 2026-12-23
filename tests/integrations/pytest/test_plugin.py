"""The tests call the plugin hooks directly. ``test_protean_env.py`` runs them inside pytest."""

import argparse
import os
from types import SimpleNamespace
from unittest import mock

import pytest

from protean.domain.helpers import ENV_PINNED_VAR
from protean.integrations.pytest.plugin import (
    pytest_addoption,
    pytest_configure,
    pytest_load_initial_conftests,
)


def _early_config(*args: str) -> SimpleNamespace:
    parser = argparse.ArgumentParser()
    pytest_addoption(SimpleNamespace(addoption=parser.add_argument))
    return SimpleNamespace(
        known_args_namespace=parser.parse_args(args), stash=pytest.Stash()
    )


class TestProteanEnv:
    @pytest.mark.parametrize(
        "args, shell, expected",
        [
            ([], None, "test"),
            ([], "staging", "staging"),
            (["--protean-env=memory"], None, "memory"),
            (["--protean-env=memory"], "staging", "memory"),
            (["--protean-env=test"], "staging", "test"),
            (["--protean-env=memory"], "", "memory"),
            ([], "", ""),
            (["--protean-env="], "staging", "staging"),
            (["--protean-env="], None, "test"),
            (["--protean-env= "], "staging", "staging"),
            (["--protean-env= memory "], None, "memory"),
        ],
    )
    def test_the_option_wins_then_the_shell_then_test(
        self, monkeypatch, args, shell, expected
    ):
        # ``setenv`` first, so monkeypatch restores the variable after the hook sets it.
        monkeypatch.setenv("PROTEAN_ENV", shell or "")
        if shell is None:
            monkeypatch.delenv("PROTEAN_ENV")

        pytest_load_initial_conftests(_early_config(*args))

        assert os.environ["PROTEAN_ENV"] == expected

    def test_the_option_value_stays_test_when_not_passed(self, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "staging")

        assert _early_config().known_args_namespace.protean_env == "test"


class TestPinnedEnvironment:
    """``protean verify`` pins ``PROTEAN_ENV`` for the pytest run it starts."""

    @pytest.mark.parametrize(
        "dist, pin_left",
        [("no", False), ("load", True)],
        ids=["process-that-runs-tests", "xdist-controller"],
    )
    def test_the_pin_stays_only_for_xdist_workers(self, monkeypatch, dist, pin_left):
        monkeypatch.setenv("PROTEAN_ENV", "staging")
        monkeypatch.setenv(ENV_PINNED_VAR, "1")
        early = _early_config("--protean-env=memory")
        config = SimpleNamespace(
            option=early.known_args_namespace,
            stash=early.stash,
            getoption=lambda name, default=None: dist if name == "dist" else default,
            addinivalue_line=lambda name, line: None,
        )

        pytest_load_initial_conftests(early)
        pytest_configure(config)

        assert os.environ["PROTEAN_ENV"] == "staging"
        assert (ENV_PINNED_VAR in os.environ) is pin_left


class TestPluginHooks:
    def test_protean_env_option_registered(self):
        parser = mock.MagicMock()
        pytest_addoption(parser)

        calls = parser.addoption.call_args_list
        option_names = [call.args[0] for call in calls]
        assert "--protean-env" in option_names
        assert "--update-snapshots" in option_names

    def test_standard_markers_registered(self):
        config = mock.MagicMock(option=argparse.Namespace())
        config.getoption.return_value = "test"

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PROTEAN_ENV", None)
            pytest_configure(config)

        marker_calls = [call.args for call in config.addinivalue_line.call_args_list]
        marker_lines = [args[1] for args in marker_calls if args[0] == "markers"]
        marker_names = [m.split(":")[0].strip() for m in marker_lines]

        assert "domain" in marker_names
        assert "application" in marker_names
        assert "integration" in marker_names
        assert "slow" in marker_names

    def test_update_snapshots_sets_module_flag(self):
        import protean.testing as testing_mod

        config = mock.MagicMock(option=argparse.Namespace())

        def _getoption(name, default=None):
            if name == "--update-snapshots":
                return True
            return default or "test"

        config.getoption.side_effect = _getoption

        original = testing_mod._update_snapshots
        try:
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PROTEAN_ENV", None)
                pytest_configure(config)
            assert testing_mod._update_snapshots is True
        finally:
            testing_mod._update_snapshots = original
