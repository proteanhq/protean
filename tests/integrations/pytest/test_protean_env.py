"""Each test runs pytest in a child process, on a project with ``[test]`` and ``[memory]`` overlays."""

import shutil
from pathlib import Path

import pytest

from tests.support.project_tests import passed_count, run_tests_in

pytestmark = pytest.mark.no_test_domain

CHECKS = Path(__file__).parent / "project_checks"

BASE = "base"
TEST = "from-test-overlay"
MEMORY = "from-memory-overlay"


@pytest.fixture
def assert_overlay(tmp_path):
    """Run the project's test with the given options and check the greeting it finds."""

    def run(
        expected: str,
        *args: str,
        conftest: str | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        project = tmp_path / "project"
        shutil.copytree(CHECKS / "overlay", project)
        if conftest is not None:
            (project / "tests").mkdir()
            shutil.copyfile(
                CHECKS / "conftests" / f"{conftest}.py", project / "tests/conftest.py"
            )
        result = run_tests_in(
            project,
            [CHECKS / "test_overlay.py"],
            env={"EXPECTED_GREETING": expected, **(env or {})},
            args=args,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert passed_count(result) == 1

    return run


class TestPrecedence:
    def test_the_option_wins_over_the_shell(self, assert_overlay):
        """``--protean-env`` replaces a ``PROTEAN_ENV`` the shell set (#2945)."""
        assert_overlay(MEMORY, "--protean-env=memory", env={"PROTEAN_ENV": "test"})

    def test_an_option_in_addopts_wins_over_the_shell(self, assert_overlay):
        assert_overlay(
            MEMORY,
            env={"PROTEAN_ENV": "test", "PYTEST_ADDOPTS": "--protean-env=memory"},
        )

    def test_an_empty_shell_value_still_selects_the_base_configuration(
        self, assert_overlay
    ):
        assert_overlay(BASE, env={"PROTEAN_ENV": ""})

    def test_xdist_workers_use_the_option(self, assert_overlay):
        assert_overlay(
            MEMORY, "--protean-env=memory", "-n1", env={"PROTEAN_ENV": "test"}
        )


class TestConftestThatImportsTheDomain:
    """A domain that a ``conftest.py`` imports at module level applies the overlay (#2946)."""

    def test_the_default_overlay_applies(self, assert_overlay):
        assert_overlay(TEST, conftest="imports_domain")

    def test_the_overlay_the_option_names_applies(self, assert_overlay):
        assert_overlay(
            MEMORY,
            "--protean-env=memory",
            conftest="imports_domain",
            env={"PROTEAN_ENV": "test"},
        )


def test_a_value_the_conftest_assigns_is_kept(assert_overlay):
    assert_overlay(MEMORY, "--protean-env=test", conftest="assigns_env")


def test_the_option_applies_when_a_conftest_registers_the_plugin(assert_overlay):
    """Pytest skips ``pytest_load_initial_conftests`` for a plugin registered this late."""
    assert_overlay(
        MEMORY,
        "--protean-env=memory",
        conftest="registers_plugin",
        env={"PROTEAN_ENV": "test", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
    )


@pytest.mark.parametrize(
    "args, expected",
    [
        pytest.param([], MEMORY, id="kept-without-the-option"),
        pytest.param(["--protean-env=test"], TEST, id="replaced-by-the-option"),
    ],
)
def test_a_value_set_by_the_conftest_that_registers_the_plugin(
    assert_overlay, args, expected
):
    assert_overlay(
        expected,
        *args,
        conftest="registers_plugin_and_sets_env",
        env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
    )
