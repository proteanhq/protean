"""Tests for ``scripts/check_complexity_snapshot.py`` and the CI step that runs it.

Each script test writes a base and a HEAD snapshot to a temporary folder and runs
``scripts/check_complexity_snapshot.py`` on them, so no test writes to the
repository or runs git. The CI test reads ``.github/workflows/ci.yml``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.no_test_domain

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_complexity_snapshot.py"


def snapshot(*functions: tuple[str, str, int]) -> list[dict]:
    """Build a snapshot from `(path, function name, complexity)` triples."""
    by_path: dict[str, list[dict]] = {}
    for path, name, complexity in functions:
        by_path.setdefault(path, []).append({"name": name, "complexity": complexity})
    return [
        {"path": path, "file_name": Path(path).name, "functions": entries}
        for path, entries in by_path.items()
    ]


def run(tmp_path: Path, base: list | None, head: list) -> subprocess.CompletedProcess:
    base_file = tmp_path / "base.json"
    head_file = tmp_path / "head.json"
    if base is not None:
        base_file.write_text(json.dumps(base), encoding="utf-8")
    head_file.write_text(json.dumps(head), encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--base",
            str(base_file),
            "--head",
            str(head_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


LISTED = ("src/protean/core/a.py", "Thing::method", 20)


def test_an_added_function_fails(tmp_path):
    added = ("src/protean/core/b.py", "build", 18)
    result = run(tmp_path, snapshot(LISTED), snapshot(LISTED, added))

    assert result.returncode == 1
    assert "src/protean/core/b.py: build: base not listed, HEAD 18" in result.stdout
    assert "Thing::method" not in result.stdout


def test_a_function_added_to_an_empty_snapshot_fails(tmp_path):
    result = run(tmp_path, [], snapshot(LISTED))

    assert result.returncode == 1
    assert (
        "src/protean/core/a.py: Thing::method: base not listed, HEAD 20"
        in result.stdout
    )


def test_a_higher_number_fails(tmp_path):
    raised = ("src/protean/core/a.py", "Thing::method", 21)
    result = run(tmp_path, snapshot(LISTED), snapshot(raised))

    assert result.returncode == 1
    assert "src/protean/core/a.py: Thing::method: base 20, HEAD 21" in result.stdout


def test_a_lower_number_passes(tmp_path):
    lowered = ("src/protean/core/a.py", "Thing::method", 17)
    result = run(tmp_path, snapshot(LISTED), snapshot(lowered))

    assert result.returncode == 0, result.stdout


def test_a_removed_function_passes(tmp_path):
    other = ("src/protean/core/b.py", "build", 18)
    result = run(tmp_path, snapshot(LISTED, other), snapshot(other))

    assert result.returncode == 0, result.stdout


def test_a_moved_function_fails_as_added(tmp_path):
    moved = ("src/protean/core/c.py", "Thing::method", 20)
    result = run(tmp_path, snapshot(LISTED), snapshot(moved))

    assert result.returncode == 1
    assert (
        "src/protean/core/c.py: Thing::method: base not listed, HEAD 20"
        in result.stdout
    )


def test_a_second_same_named_function_in_one_file_fails(tmp_path):
    # complexipy names a second function with a repeated name `name#2`.
    second = ("src/protean/core/a.py", "Thing::method#2", 16)
    result = run(tmp_path, snapshot(LISTED), snapshot(LISTED, second))

    assert result.returncode == 1
    assert (
        "src/protean/core/a.py: Thing::method#2: base not listed, HEAD 16"
        in result.stdout
    )
    assert "Thing::method: " not in result.stdout


def test_a_repeated_key_fails_loudly(tmp_path):
    result = run(tmp_path, snapshot(LISTED), snapshot(LISTED, LISTED))

    assert result.returncode == 1
    assert "lists src/protean/core/a.py: Thing::method twice" in result.stderr


def test_an_emptied_snapshot_passes(tmp_path):
    result = run(tmp_path, snapshot(LISTED), [])

    assert result.returncode == 0, result.stdout
    assert "adds no function" in result.stdout


def test_head_defaults_to_the_snapshot_in_the_working_folder(tmp_path):
    (tmp_path / "base.json").write_text(json.dumps([]), encoding="utf-8")
    (tmp_path / "complexipy-snapshot.json").write_text(
        json.dumps(snapshot(LISTED)), encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--base", "base.json"],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )

    assert result.returncode == 1
    assert (
        "src/protean/core/a.py: Thing::method: base not listed, HEAD 20"
        in result.stdout
    )


def test_a_missing_base_snapshot_passes_and_says_why(tmp_path):
    result = run(tmp_path, None, snapshot(LISTED))

    assert result.returncode == 0
    assert "base commit has no complexity snapshot" in result.stdout


@pytest.mark.parametrize(
    "contents",
    [pytest.param([], id="empty"), pytest.param(snapshot(LISTED), id="one-entry")],
)
def test_identical_snapshots_pass(tmp_path, contents):
    result = run(tmp_path, contents, contents)

    assert result.returncode == 0, result.stdout
    assert "adds no function" in result.stdout


def test_ci_runs_the_comparison_after_the_complexity_check():
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )
    lint = workflow["jobs"]["lint"]
    names = [step.get("name") for step in lint["steps"]]
    step = lint["steps"][names.index("Snapshot adds no function")]

    assert lint["name"] == "Lint (ruff)"
    assert names.index("Snapshot adds no function") == (
        names.index("Cognitive complexity") + 1
    )
    assert step["env"]["BASE_SHA"] == (
        "${{ github.event_name == 'pull_request' && "
        "github.event.pull_request.base.sha || "
        "needs.changes.outputs.passing-sha || github.event.before }}"
    )
    assert "scripts/check_complexity_snapshot.py" in step["run"]
