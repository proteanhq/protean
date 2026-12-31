import os
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.no_test_domain

ROOT = Path(__file__).resolve().parents[1]


def _selected(tmp_path: Path) -> list[str]:
    """Run the Docs lane's file selection and return the paths it gives pytest."""
    workflow = ROOT / ".github" / "workflows" / "ci.yml"
    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
    script = next(
        step["run"]
        for step in jobs["docs-lane"]["steps"]
        if step.get("name") == "Run the tests that read the docs"
    )
    selection, found, _ = script.partition("xargs ")
    assert found, "the step no longer passes its selection to xargs"
    subprocess.run(
        ["bash", "-e", "-c", selection],
        check=True,
        cwd=ROOT,
        env=os.environ | {"RUNNER_TEMP": str(tmp_path)},
        capture_output=True,
    )
    return (tmp_path / "docs-tests.txt").read_text(encoding="utf-8").splitlines()


def test_docs_lane_selects_the_tests_that_read_source_text(tmp_path):
    selected = _selected(tmp_path)

    assert "tests/utils/test_backoff.py" in selected  # calls inspect.getsource
    assert "tests/test_decorator_options_documented.py" in selected  # reads __doc__


def test_docs_lane_selects_no_file_of_the_affected_test_project(tmp_path):
    """The conftest of that project clashes with the one of the main suite."""
    selected = _selected(tmp_path)

    assert "tests/docs" in selected
    assert "tests/cli/test_affected.py" in selected
    assert [path for path in selected if "/affected_project/" in path] == []
