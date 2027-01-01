"""Each example folder holds the page's ``conftest.py`` and a test module that uses it.

The application-tests folder holds the page's BDD steps, and
``test_application_tests.py`` runs them.
"""

import ast
import json
import os
import re
import shlex
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from protean import Domain
from protean.adapters.broker.inline import InlineBroker
from protean.adapters.database.memory import MemoryDatabase
from protean.adapters.event_store.memory import MemoryEventStore
from protean.domain.config import Config2
from tests.docs.support import (
    DOCS_SRC,
    assert_process_runs_the_handler,
    domain_from_config,
    initialized,
    outcome_counts,
    run_example_tests,
    set_protean_env,
)
from tests.shared import MESSAGE_DB_URI, POSTGRES_URI, REDIS_URI, provider_adapter

pytestmark = pytest.mark.no_test_domain

FOLDER = DOCS_SRC / "guides/testing/fixtures-and-patterns"
CONFIG = "guides/testing/fixtures-and-patterns/dual_mode/domain.toml"


def test_the_minimal_conftest_and_clock_examples_pass():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/minimal/test_patterns.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 6}


def test_the_minimal_conftest_resets_data_between_tests():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/minimal/test_orders.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 3}


# A bare "sqlite" id would become a keyword, and the suite's conftest skips a
# test with that keyword unless --sqlite is given. SQLite needs no service.
@pytest.mark.parametrize(
    "env",
    [
        pytest.param({}, id="default-memory"),
        pytest.param({"TEST_DB": "sqlite"}, id="sqlite-adapter"),
        pytest.param(
            {"TEST_DB": "postgresql", "DATABASE_URL": POSTGRES_URI},
            id="postgresql",
            marks=pytest.mark.postgresql,
        ),
        pytest.param({"REDIS_URL": REDIS_URI}, id="redis", marks=pytest.mark.redis),
        pytest.param(
            {"MESSAGE_DB_URL": MESSAGE_DB_URI},
            id="message_db",
            marks=pytest.mark.message_db,
        ),
        pytest.param(
            {
                "TEST_DB": "postgresql",
                "DATABASE_URL": POSTGRES_URI,
                "REDIS_URL": REDIS_URI,
                "MESSAGE_DB_URL": MESSAGE_DB_URI,
            },
            id="every-adapter",
            marks=[
                pytest.mark.postgresql,
                pytest.mark.redis,
                pytest.mark.message_db,
            ],
        ),
    ],
)
def test_the_integration_ready_conftest_follows_the_environment(env):
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/integration_ready/test_provider.py",
        env=env,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 4}


@pytest.mark.postgresql
@pytest.mark.redis
def test_the_custom_configuration_moves_its_folder_to_real_adapters():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/custom_config/test_provider.py",
        env={"DATABASE_URL": POSTGRES_URI, "REDIS_URL": REDIS_URI},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 3}


def test_the_anti_pattern_examples_pass():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/minimal/test_anti_patterns.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 7}


def test_the_manual_cleanup_resets_data_between_tests():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/manual_cleanup/test_cleanup.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 4}


def test_the_library_tests_register_module_level_classes_in_a_per_test_domain():
    result = run_example_tests(
        "guides/testing/fixtures-and-patterns/library/test_library.py"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 2}


@pytest.mark.parametrize(
    "path",
    [
        "guides/testing/fixtures-and-patterns/library/test_library.py",
        "patterns/testing-event-driven-flows/test_error_handling.py",
    ],
)
def test_library_path_tests_initialise_their_domain_without_traversal(path):
    # `init(traverse=False)` claims no folder, so the per-test domain leaves the
    # folder to the application's domain.
    tree = ast.parse((DOCS_SRC / path).read_text())
    init_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "init"
    ]

    assert init_calls
    for call in init_calls:
        traverse = [kw.value for kw in call.keywords if kw.arg == "traverse"]
        assert len(traverse) == 1 and isinstance(traverse[0], ast.Constant)
        assert traverse[0].value is False


@pytest.fixture
def domain_in(tmp_path, monkeypatch) -> Callable[[str | None], Domain]:
    def _load(env: str | None) -> Domain:
        set_protean_env(monkeypatch, env)
        return domain_from_config(CONFIG, tmp_path)

    return _load


@pytest.fixture
def config_in(domain_in) -> Callable[[str | None], Config2]:
    return lambda env: domain_in(env).config


def test_the_base_configuration_names_real_adapters(config_in):
    config = config_in(None)

    assert config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://localhost/myapp_local",
    }
    assert config["event_store"]["provider"] == "message_db"
    assert config["brokers"]["default"]["provider"] == "redis"
    assert config["event_processing"] == "async"
    assert config["command_processing"] == "async"


def test_the_test_overlay_changes_the_database_uri_and_the_sync_modes(config_in):
    config = config_in("test")

    assert config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://localhost/myapp_test",
    }
    assert config["event_store"]["provider"] == "message_db"
    assert config["brokers"]["default"]["provider"] == "redis"
    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"


def test_the_memory_overlay_replaces_every_provider(config_in):
    config = config_in("memory")

    assert config["databases"]["default"]["provider"] == "memory"
    assert config["event_store"]["provider"] == "memory"
    assert config["brokers"]["default"]["provider"] == "inline"
    assert config["event_processing"] == "sync"
    assert config["command_processing"] == "sync"


@pytest.fixture
def memory_domain(domain_in) -> Domain:
    return domain_in("memory")


def test_the_memory_overlay_builds_the_memory_adapters(memory_domain):
    with initialized(memory_domain) as domain:
        assert type(provider_adapter(domain)) is MemoryDatabase
        assert type(domain.brokers["default"]._adapter) is InlineBroker
        assert type(domain.event_store._adapter) is MemoryEventStore


def test_the_memory_overlay_handles_a_command_before_process_returns(memory_domain):
    assert_process_runs_the_handler(memory_domain)


# Records the environment and the tests of each pytest run.
RECORDER = """
import json
import os
from pathlib import Path


def pytest_collection_finish(session):
    Path("run.json").write_text(
        json.dumps([os.environ["PROTEAN_ENV"], [i.nodeid for i in session.items]])
    )
"""
BOOK = "tests/unit/test_book.py::test_publish_changes_status"
ORDER = "tests/unit/test_book.py::test_order_is_placed"
BDD = "tests/bdd/test_register.py::test_register"
APPLICATION = "tests/application/test_place.py::test_place"
INTEGRATION = "tests/integration/test_store.py::test_store"
EVERYWHERE = [APPLICATION, BDD, INTEGRATION, ORDER, BOOK]


@pytest.fixture
def project(tmp_path) -> Path:
    (tmp_path / "conftest.py").write_text(RECORDER)
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nasyncio_default_fixture_loop_scope = function\n"
    )
    for test in EVERYWHERE:
        path, name = test.split("::")
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a") as f:
            f.write(f"def {name}():\n    pass\n\n\n")
    return tmp_path


def _pytest_commands(section: str) -> list[str]:
    text = (FOLDER / "commands.sh").read_text()
    start, end = f"# --8<-- [start:{section}]\n", f"# --8<-- [end:{section}]"
    lines = text.split(start)[1].split(end)[0].splitlines()
    return [line for line in lines if line and not line.startswith("#")]


def _run_recorded(command: str, project: Path) -> tuple[str, list[str]]:
    """Run ``command`` in ``project`` and return its environment and its tests."""
    words = shlex.split(command)
    settings = [word for word in words if re.match(r"[A-Z_]+=", word)]
    program, *args = words[len(settings) :]
    assert program == "pytest"
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTEST_", "COV_", "PROTEAN_"))
    }
    env |= dict(setting.split("=", 1) for setting in settings)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
        cwd=project,
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    protean_env, tests = json.loads((project / "run.json").read_text())
    return protean_env, sorted(tests)


@pytest.mark.parametrize(
    ("section", "expected"),
    [
        ("switch_adapters", [("test", EVERYWHERE)] * 3),
        (
            "integration_folder",
            [("test", [APPLICATION, BDD, ORDER, BOOK]), ("test", [INTEGRATION])],
        ),
        ("modes", [("memory", EVERYWHERE), ("test", EVERYWHERE)]),
        (
            "memory",
            [("memory", EVERYWHERE), ("memory", [APPLICATION]), ("memory", EVERYWHERE)],
        ),
        (
            "by_directory",
            [("test", [ORDER, BOOK]), ("test", [BDD]), ("test", [INTEGRATION])],
        ),
        (
            "by_keyword",
            [("test", [ORDER]), ("test", [ORDER, BOOK]), ("test", [BOOK])],
        ),
    ],
)
def test_each_displayed_command_runs_the_tests_it_names(section, expected, project):
    runs = [_run_recorded(command, project) for command in _pytest_commands(section)]

    assert runs == [(env, sorted(tests)) for env, tests in expected]


def test_the_makefile_targets_run_in_memory(project):
    text = (FOLDER / "dual_mode/Makefile").read_text()
    targets = re.findall(r"^([\w-]+):.*\n\t(.+)$", text, re.MULTILINE)

    assert [name for name, _ in targets] == ["test-memory", "test-memory-fast"]
    for _, command in targets:
        assert _run_recorded(command, project) == ("memory", sorted(EVERYWHERE))


def test_the_fast_lane_runs_in_memory_without_services():
    jobs = yaml.safe_load((FOLDER / "dual_mode/ci.yml").read_text())

    assert list(jobs) == ["test-memory"]
    assert "services" not in jobs["test-memory"]
    runs = [step["run"] for step in jobs["test-memory"]["steps"] if "run" in step]
    assert runs == ["uv sync --group test", "uv run pytest --protean-env memory"]


def test_the_warning_filter_turns_a_user_warning_into_a_failure(project):
    settings = tomllib.loads((FOLDER / "warnings_as_errors.toml").read_text())
    filters = settings["tool"]["pytest"]["ini_options"]["filterwarnings"]
    (project / "pytest.ini").write_text(
        "[pytest]\nasyncio_default_fixture_loop_scope = function\nfilterwarnings =\n"
        + "".join(f"    {f}\n" for f in filters)
    )
    (project / "tests/test_warns.py").write_text(
        "import warnings\n\n\ndef test_warns():\n    warnings.warn('down')\n"
    )

    with pytest.raises(AssertionError, match="UserWarning: down"):
        _run_recorded("pytest tests/test_warns.py", project)


def test_the_coverage_settings_measure_the_application_without_its_setup_files():
    settings = tomllib.loads((FOLDER / "coverage.toml").read_text())

    assert settings["tool"]["coverage"]["run"] == {
        "source": ["myapp"],
        "omit": ["myapp/__init__.py", "myapp/config.py"],
    }
