from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.scaffold import CreateFileOperation
from protean.scaffold.add_plan import plan_add_slice
from tests.support.project_tests import passed_count, project_env, run_tests_in

# These tests generate and start their own projects, so the autouse domain
# fixture would build an unused Domain for each test.
pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

_PACKAGE = "scaffolded"

# The files an `aggregate` slice writes, relative to the project root.
_SLICE_FILES = (
    "src/scaffolded/order/__init__.py",
    "src/scaffolded/order/identity.py",
    "src/scaffolded/order/aggregate_base.py",
    "src/scaffolded/order/aggregate.py",
    "src/scaffolded/order/commands.py",
    "src/scaffolded/order/events.py",
    "src/scaffolded/order/command_handlers.py",
    "src/scaffolded/order/projection.py",
    "src/scaffolded/order/projectors.py",
)


def _generate(tmp_path: Path, name: str = _PACKAGE) -> Path:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    result = CliRunner().invoke(
        app,
        ["new", name, "-o", str(out), "--defaults", "--skip-setup"],
    )
    assert result.exit_code == 0, f"protean new failed: {result.output}"
    return out / name


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _materialize(project: Path, plan) -> None:
    """Write a plan's create operations into *project*, as apply would."""
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        target = project / op.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(op.content)


def test_dry_run_previews_the_create_operations(tmp_path):
    project = _generate(tmp_path)

    result = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project), "--dry-run"]
    )

    assert result.exit_code == 0, result.output
    for path in _SLICE_FILES:
        assert f"create {path}" in result.output, (
            f"preview did not name a create for {path}:\n{result.output}"
        )


def test_dry_run_writes_nothing(tmp_path):
    project = _generate(tmp_path)

    before = _snapshot(project)
    result = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project), "--dry-run"]
    )
    after = _snapshot(project)

    assert result.exit_code == 0, result.output
    assert before == after, "a --dry-run add must not touch the project tree"


def test_default_applies_the_slice_and_a_rerun_conflicts(tmp_path):
    project = _generate(tmp_path)

    result = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project)]
    )

    assert result.exit_code == 0, result.output
    for path in _SLICE_FILES:
        assert (project / path).is_file(), f"add did not write {path}:\n{result.output}"
        assert path in result.output, (
            f"the confirmation did not name {path}:\n{result.output}"
        )

    # Create-only apply refuses to overwrite a file, so a re-run conflicts.
    after_first = _snapshot(project)
    rerun = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project)]
    )

    assert rerun.exit_code == 1, rerun.output
    assert _snapshot(project) == after_first, "a conflicting re-run must change nothing"


def test_apply_flag_applies_the_slice(tmp_path):
    project = _generate(tmp_path)

    result = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project), "--apply"]
    )

    assert result.exit_code == 0, result.output
    for path in _SLICE_FILES:
        assert (project / path).is_file(), f"--apply did not write {path}"


def test_dry_run_and_apply_together_is_a_usage_error(tmp_path):
    project = _generate(tmp_path)

    before = _snapshot(project)
    result = CliRunner().invoke(
        app,
        ["add", "aggregate", "Order", "--path", str(project), "--dry-run", "--apply"],
    )
    after = _snapshot(project)

    assert result.exit_code == 2, result.output
    assert "cannot be used together" in result.output, (
        f"the error should explain the flags conflict:\n{result.output}"
    )
    assert before == after, "a rejected flag combination must not touch the tree"


def test_mid_apply_failure_leaves_the_tree_unchanged(tmp_path):
    """A failure after the pre-flight runs the rollback.

    The pre-flight cannot see the slice files as conflicts: their parent is a
    file, so they do not exist. Apply starts writing and fails on the first file.
    """
    project = _generate(tmp_path)

    # A regular file named `order` sits exactly where `src/scaffolded/order/` must
    # be created, so mkdir/write under it raises NotADirectoryError mid-apply.
    clash = project / "src/scaffolded/order"
    clash.write_text("not a directory\n")

    before = _snapshot(project)
    result = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project)]
    )
    after = _snapshot(project)

    assert result.exit_code == 1, result.output
    assert before == after, "a failed apply must roll the tree back unchanged"
    assert clash.read_text() == "not a directory\n"


def test_apply_then_verify_is_green(tmp_path):
    """``protean verify`` runs in a real subprocess, as in the verify end-to-end test.

    Verify runs init, check and the project's pytest suite. A slice that is
    placed wrong or does not check clean fails it.
    """
    project = _generate(tmp_path)

    result = CliRunner().invoke(
        app, ["add", "aggregate", "Order", "--path", str(project)]
    )
    assert result.exit_code == 0, result.output
    # The base project passes verify on its own, so the test first checks that
    # apply wrote the slice.
    for path in _SLICE_FILES:
        assert (project / path).is_file(), f"apply did not write {path}"

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "protean",
            "verify",
            "-d",
            "src/scaffolded/domain.py:scaffolded",
            "--path",
            ".",
        ],
        cwd=project,
        env=project_env(project),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )

    assert completed.returncode == 0, (
        "protean verify must pass after applying the slice:\n"
        f"{completed.stdout}\n{completed.stderr}"
    )


def test_planned_slices_load_and_register_under_traversal(tmp_path):
    """The planned slices for a single-word and a multi-word aggregate load under traversal.

    A slice that is placed wrong makes ``init(traverse=True)`` crash or find too
    few elements. An ``__init__.py`` with side effects or an import that does not
    resolve does the same. A broken ``create`` factory or a handler without its
    decorator can still leave the names in the registry. The check in the project
    therefore also processes each create command through the generated handler.
    Traversal has to find the multi-word slice in ``order_item/`` under the
    derived class names.
    """
    project = _generate(tmp_path)
    for name in ("Order", "order_item"):
        _materialize(project, plan_add_slice(str(project), "aggregate", name))

    result = run_tests_in(
        project,
        [Path(__file__).parent / "project_checks" / "test_added_slices.py"],
        "tests/scaffolded/application",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert passed_count(result) == 4, result.stdout


def test_unsupported_type_exits_nonzero_and_writes_nothing(tmp_path):
    project = _generate(tmp_path)

    before = _snapshot(project)
    result = CliRunner().invoke(app, ["add", "widget", "Foo", "--path", str(project)])
    after = _snapshot(project)

    # 2 is the documented usage exit code, so the test checks for exactly 2.
    assert result.exit_code == 2, result.output
    assert "aggregate" in result.output, (
        f"the error should name aggregate as the supported type:\n{result.output}"
    )
    assert before == after, "a rejected add must not touch the project tree"


def test_keyword_name_exits_two_and_writes_nothing(tmp_path):
    """A slice named after a Python keyword would not compile."""
    project = _generate(tmp_path)

    before = _snapshot(project)
    result = CliRunner().invoke(
        app, ["add", "aggregate", "class", "--path", str(project)]
    )
    after = _snapshot(project)

    assert result.exit_code == 2, result.output
    assert "keyword" in result.output, (
        f"the error should explain the name is a Python keyword:\n{result.output}"
    )
    assert before == after, "a rejected add must not touch the project tree"
