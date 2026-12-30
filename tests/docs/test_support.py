import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from protean import Domain
from tests.docs import support
from tests.docs.support import (
    REPO_ROOT,
    initialized,
    load_example,
    module_name_for,
    outcome_counts,
    run_example_tests,
)

pytestmark = pytest.mark.no_test_domain

SUPPORT_CHECKS = Path(__file__).parent / "support_checks"


def test_module_name_is_built_from_the_path():
    assert (
        module_name_for("guides/getting-started/es-tutorial/ch08/domain.py")
        == "docs_src_guides_getting_started_es_tutorial_ch08_domain"
    )


def test_loads_an_example_and_registers_it():
    module = load_example("guides/getting-started/hello/domain.py")

    assert module.__name__ == "docs_src_guides_getting_started_hello_domain"
    assert sys.modules[module.__name__] is module
    assert isinstance(module.domain, Domain)
    with module.domain.domain_context():
        task = module.Task(title="Buy groceries")
        repo = module.domain.repository_for(module.Task)
        repo.add(task)
        assert repo.get(task.task_id).title == "Buy groceries"
        assert repo.get(task.task_id).done is False


def test_a_missing_example_raises():
    with pytest.raises(FileNotFoundError, match="no docs_src example at nope.py"):
        load_example("nope.py")


def test_a_failing_example_is_not_left_in_sys_modules(tmp_path):
    (tmp_path / "broken.py").write_text("raise RuntimeError('boom')\n")

    with pytest.raises(RuntimeError, match="boom"):
        load_example("broken.py", root=tmp_path)

    assert module_name_for("broken.py") not in sys.modules


RUNNER_CHECKS = Path(__file__).parent / "runner_checks"


def _place(tmp_path, name, path):
    """Copy ``runner_checks/<name>`` to ``path`` under ``tmp_path``."""
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    shutil.copy(RUNNER_CHECKS / name, target)


def test_an_example_initializes_its_own_domain(tmp_path):
    _place(tmp_path, "good.py", "good/domain.py")

    module = load_example("good/domain.py", root=tmp_path)

    assert module.domain._validated
    assert module.Thing in [
        record.cls for record in module.domain.registry.aggregates.values()
    ]


def test_the_loader_leaves_an_uninitialized_domain_as_it_is(tmp_path):
    # The domain has an unresolved reference, so an init() after the example
    # would raise.
    _place(tmp_path, "leaves_domain_uninitialized.py", "uninit/domain.py")

    module = load_example("uninit/domain.py", root=tmp_path)

    assert not module.domain._validated


def test_an_example_runs_once_and_is_in_sys_modules_while_it_runs(
    tmp_path, monkeypatch
):
    # init() imports every file in the example's folder. It would run the
    # example a second time if the loader had not put it in sys.modules
    # before running it. The second init() traverses the folder again.
    count = tmp_path / "count.txt"
    monkeypatch.setenv("RUN_COUNT_FILE", str(count))
    _place(tmp_path, "counts_runs.py", "counted/domain.py")

    module = load_example("counted/domain.py", root=tmp_path)
    module.domain.init()

    assert count.read_text(encoding="utf-8") == "ran, in sys.modules: True\n"


def test_an_example_whose_domain_fails_init_is_not_left_in_sys_modules(tmp_path):
    target = tmp_path / "broken" / "domain.py"
    target.parent.mkdir()
    shutil.copy(SUPPORT_CHECKS / "broken_domain.py", target)

    with pytest.raises(Exception, match="Missing"):
        load_example("broken/domain.py", root=tmp_path)

    assert module_name_for("broken/domain.py") not in sys.modules


def test_a_second_test_can_load_the_example_a_first_test_loaded():
    # The child runs the two tests in file order. The second passes only if
    # the autouse fixture closed the first test's domain, because a live
    # domain keeps its folder and the second init() would fail to claim it.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(SUPPORT_CHECKS / "reload_pair.py"),
            "-p",
            "no:randomly",
            "-p",
            "no:cacheprovider",
            "-q",
        ],
        check=False,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )

    assert outcome_counts(result) == {"passed": 2}, result.stdout


@pytest.mark.parametrize(
    ("section", "provider"),
    [
        ("databases", "postgresql"),
        ("caches", "redis"),
        ("brokers", "redis"),
        ("event_store", "message_db"),
    ],
)
def test_initialized_refuses_a_real_provider_before_init(
    tmp_path, monkeypatch, section, provider
):
    domain = Domain(root_path=str(tmp_path), name="Guarded")
    entry = {"provider": provider}
    if section == "event_store":
        domain.config[section] = entry
    else:
        domain.config[section]["extra"] = entry
    inits = []
    monkeypatch.setattr(domain, "init", lambda **kwargs: inits.append(kwargs))

    with (
        pytest.raises(AssertionError, match=f"not in memory.*{provider}"),
        initialized(domain),
    ):
        pass

    assert inits == []


def _example(tmp_path, name):
    """Copy ``support_checks/<name>`` to ``tmp_path`` and return its new name."""
    shutil.copy(SUPPORT_CHECKS / name, tmp_path / "test_example.py")
    return "test_example.py"


def test_a_passing_example_exits_zero_and_reports_its_count(tmp_path):
    path = _example(tmp_path, "one_passing.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 1}


def test_a_failing_example_names_the_failing_test(tmp_path):
    path = _example(tmp_path, "one_failing.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 1
    assert " test_bad " in result.stdout
    assert " test_good " not in result.stdout
    assert outcome_counts(result) == {"failed": 1, "passed": 1}


def test_an_example_without_tests_exits_five(tmp_path):
    path = _example(tmp_path, "no_tests.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 5


def test_env_reaches_the_child(tmp_path):
    path = _example(tmp_path, "reads_env_flag.py")

    result = run_example_tests(path, root=tmp_path, env={"DOCS_EXAMPLE_FLAG": "on"})

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_example_root_is_importable_in_the_child(tmp_path):
    (tmp_path / "support_check_helper.py").write_text("VALUE = 42\n")
    path = _example(tmp_path, "imports_from_root.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_a_package_parent_is_importable_in_the_child(tmp_path):
    package = tmp_path / "guides" / "shared" / "support_check_shop"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("NAME = 'support_check_shop'\n")
    path = _example(tmp_path, "imports_package.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_repo_pytest_config_does_not_apply(tmp_path):
    # A config above the example turns on --doctest-modules, as the repo's
    # pyproject.toml does for a docs_src example. Without the empty -c config,
    # pytest would find it, collect this docstring and fail it.
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\naddopts = "--doctest-modules"\n'
    )
    path = _example(tmp_path, "failing_doctest.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 1}


def test_files_the_example_writes_land_outside_the_repo(tmp_path):
    path = _example(tmp_path, "writes_a_file.py")

    result = run_example_tests(path, root=tmp_path, args=["-s"])

    assert result.returncode == 0, result.stdout + result.stderr
    cwd = Path(re.search(r"cwd=(\S+)", result.stdout).group(1))
    assert cwd.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert not cwd.exists()
    assert not (REPO_ROOT / "docs_example_output.txt").exists()
    assert not (tmp_path / "docs_example_output.txt").exists()
    assert not (tmp_path / "__pycache__").exists()
    assert not (tmp_path / ".pytest_cache").exists()


def test_pytest_settings_in_the_parent_env_do_not_reach_the_child(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-W error")
    monkeypatch.setenv("PROTEAN_ENV", "docs-parent")
    path = _example(tmp_path, "checks_parent_env.py")

    result = run_example_tests(path, root=tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": 1}


def test_env_can_pass_a_pytest_setting_on(tmp_path):
    path = _example(tmp_path, "reads_chosen_env.py")

    result = run_example_tests(path, root=tmp_path, env={"PROTEAN_ENV": "chosen"})

    assert result.returncode == 0, result.stdout + result.stderr


def test_a_run_that_times_out_reports_its_output(tmp_path, monkeypatch):
    monkeypatch.setattr(support, "EXAMPLE_TESTS_TIMEOUT", 2)
    path = _example(tmp_path, "slow.py")
    timeouts = []

    def time_out(command, *, timeout, **kwargs):
        timeouts.append(timeout)
        raise subprocess.TimeoutExpired(
            command, timeout, output=b"started slow test\n", stderr=b"warning\n"
        )

    monkeypatch.setattr(support.subprocess, "run", time_out)

    with pytest.raises(TimeoutError, match="ran longer than 2s") as excinfo:
        run_example_tests(path, root=tmp_path)

    assert timeouts == [2]
    assert "started slow test\nwarning" in str(excinfo.value)


def test_a_missing_example_to_run_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="no docs_src example at nope.py"):
        run_example_tests("nope.py", root=tmp_path)


def _done(stdout):
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout)


def test_outcome_counts_reads_the_last_summary_line():
    stdout = (
        "collected 6 items\n\n"
        "=== 3 passed, 1 failed, 1 skipped, 2 errors in 0.12s ===\n\n"
    )

    assert outcome_counts(_done(stdout)) == {
        "passed": 3,
        "failed": 1,
        "skipped": 1,
        "errors": 2,
    }


def test_outcome_counts_folds_a_single_error_into_errors():
    assert outcome_counts(_done("=== 1 error in 0.01s ===\n")) == {"errors": 1}


def test_outcome_counts_of_no_output_is_empty():
    assert outcome_counts(_done("")) == {}
