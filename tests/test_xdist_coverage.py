import os
import shutil
import subprocess
import sys
from pathlib import Path

import coverage
import pytest

from tests.support.project_tests import project_env

pytestmark = pytest.mark.no_test_domain

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECKS = REPO_ROOT / "tests" / "project_checks"

# The body lines of `first` and `second` in `xdist_package.py`.
FIRST_BODY_LINE = 2
SECOND_BODY_LINE = 6

PYTEST = ("-m", "pytest", "-p", "no:cacheprovider", "-p", "no:protean", "-n", "1")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "pkg").mkdir()
    for source, target in (
        ("xdist_package.py", "pkg/__init__.py"),
        ("xdist_test_first.py", "test_first.py"),
        ("xdist_test_second.py", "test_second.py"),
        ("xdist_conftest.py", "conftest.py"),
    ):
        shutil.copyfile(CHECKS / source, tmp_path / target)
    (tmp_path / ".coveragerc").write_text(
        "[run]\nparallel = true\npatch = subprocess\nsource = pkg\n", encoding="utf-8"
    )
    return tmp_path


def _run(project: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    # The outer run's COVERAGE_ and PYTEST_ variables (the coverage data
    # location, the xdist worker markers, addopts) would leak into the child.
    child_env = {
        key: value
        for key, value in project_env(project).items()
        if not key.startswith(("COVERAGE_", "PYTEST_"))
    }
    child_env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT), str(project)])
    return subprocess.run(
        [sys.executable, *args],
        check=False,
        cwd=project,
        env=child_env | env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _combined_lines(project: Path) -> set[int]:
    cov = coverage.Coverage(
        data_file=str(project / ".coverage"), config_file=str(project / ".coveragerc")
    )
    cov.combine(data_paths=[str(project)])
    package = str((project / "pkg" / "__init__.py").resolve())
    return set(cov.get_data().lines(package) or [])


def test_a_worker_killed_after_its_session_keeps_its_coverage_data(project: Path):
    # With one worker, gw0 runs both test files, so its data holds both lines.
    result = _run(project, "-m", "coverage", "run", *PYTEST, LINGERING_WORKER="gw0")

    assert result.returncode == 0, result.stdout + result.stderr
    assert not (project / "lingered_to_the_end").exists()
    assert {FIRST_BODY_LINE, SECOND_BODY_LINE} <= _combined_lines(project)


def test_the_run_fails_when_a_worker_saves_no_coverage_data(project: Path):
    result = _run(project, "-m", "coverage", "run", *PYTEST, UNMEASURED_WORKER="gw0")

    assert result.returncode == pytest.ExitCode.TESTS_FAILED, (
        result.stdout + result.stderr
    )
    assert "pytest-xdist workers saved no coverage data: gw0" in result.stdout


def test_a_worker_that_runs_no_tests_does_not_fail_the_run(project: Path):
    result = _run(project, "-m", "coverage", "run", *PYTEST[:-1], "2", "test_first.py")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "saved no coverage data" not in result.stdout


def test_a_run_without_coverage_is_not_checked(project: Path):
    result = _run(project, *PYTEST)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "saved no coverage data" not in result.stdout
