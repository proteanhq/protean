"""Tests for ``scripts/classify_change.py``, which picks the CI jobs of a PR.

Each test commits its files to a new git repository in a temporary folder.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.no_test_domain

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "classify_change.py"

MODULE = '''"""Module."""


def total(items):
    """Add the items."""
    return sum(items)  # type: ignore
'''

Files = dict[str, str | None]


def _git(repo: Path, *args: str) -> None:
    # The variables keep every command inside `repo`, away from the user's config.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", "-C", str(repo), *identity, *args],
        check=True,
        capture_output=True,
        env=env,
    )


def _commit(repo: Path, files: Files) -> None:
    for name, text in files.items():
        path = repo / name
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "--allow-empty", "-m", "change")


def _classify(repo: Path, before: Files, after: Files) -> dict[str, str]:
    _git(repo, "init")
    _commit(repo, {"README.md": "start", **before})
    _commit(repo, after)
    return _run(repo)


def _run(repo: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--base", "HEAD^1"],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


@pytest.mark.parametrize(
    "path",
    [
        "docs/guides/a.md",
        "docs/assets/diagrams/a.svg",
        "mkdocs.yml",
        "changes/1.fixed.md",
        "changes/migration/v0-19/a-row.md",
        "src/protean/dx/pack/skills/a/SKILL.md",
        "plugins/protean/skills/a/SKILL.md",
    ],
)
def test_a_docs_file_is_docs_only(tmp_path: Path, path: str) -> None:
    assert _classify(tmp_path, {}, {path: "x"}) == {
        "docs-only": "true",
        "tests": "",
        "adapters": "false",
    }


@pytest.mark.parametrize(
    "path",
    [
        "pyproject.toml",
        "changes/README.txt",
        "changes/migration/a.md",
        "changes/migration/v0-19/a/b.md",
        ".github/workflows/ci.yml",
        "scripts/a.py",
        "src/protean/new.py",
        "docs_src/new.py",
        "tests/conftest.py",
        "tests/support/helpers.py",
        "tests/support/upgrade_trees/fixture_tests/test_orders.py",
        "tests/cli/affected_project/test_a.py",
        "tests/a b/test_a.py",
        "tests/$(id)/test_a.py",
    ],
)
def test_any_other_added_file_needs_the_full_suite(tmp_path: Path, path: str) -> None:
    result = _classify(tmp_path, {}, {"docs/a.md": "x", path: "x = 1\n"})

    assert result == {"docs-only": "false", "tests": "", "adapters": "false"}


def test_an_empty_change_needs_the_full_suite(tmp_path: Path) -> None:
    assert _classify(tmp_path, {}, {})["docs-only"] == "false"


@pytest.mark.parametrize("path", ["src/protean/core/a.py", "docs_src/guides/a.py"])
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Add the items.", "Return the sum."),
        ('    """Add the items."""\n', ""),
        ("\n\ndef", "\n\n# --8<-- [start:total]\ndef"),
        ("total(items)", "total(\n    items\n)"),
    ],
    ids=["docstring", "docstring removed", "comment", "layout"],
)
def test_a_source_change_outside_the_code_is_docs_only(
    tmp_path: Path, path: str, old: str, new: str
) -> None:
    assert old in MODULE
    result = _classify(tmp_path, {path: MODULE}, {path: MODULE.replace(old, new)})

    assert result["docs-only"] == "true"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("sum(items)", "max(items)"),
        ("(items):", "(items=()):"),
        ("  # type: ignore", ""),
        ("  # type: ignore", "  # pragma: no cover"),
        ("sum(items)", "sum(\n        items\n    )"),
        ("return sum", "return return"),
    ],
    ids=[
        "body",
        "signature",
        "type comment removed",
        "coverage comment",
        "layout of a line with a type comment",
        "syntax",
    ],
)
def test_a_source_change_in_the_code_needs_the_full_suite(
    tmp_path: Path, old: str, new: str
) -> None:
    assert old in MODULE
    path = "src/protean/core/a.py"
    result = _classify(tmp_path, {path: MODULE}, {path: MODULE.replace(old, new)})

    assert result["docs-only"] == "false"


@pytest.mark.parametrize("comment", ["# type: ignore[index]", "# pragma: no cover"])
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("a = f()  {c}\nb = g()\n", "a = f()\nb = g()  {c}\n"),
        ("f()  {c}\nf()\n", "f()\nf()  {c}\n"),
        ("{c}\na = f()\nb = g()\n", "a = f()\n{c}\nb = g()\n"),
    ],
    ids=["another line", "an identical line", "a line of its own"],
)
def test_a_moved_tool_comment_needs_the_full_suite(
    tmp_path: Path, before: str, after: str, comment: str
) -> None:
    path = "src/protean/core/a.py"
    result = _classify(
        tmp_path,
        {path: before.format(c=comment)},
        {path: after.format(c=comment)},
    )

    assert result["docs-only"] == "false"


@pytest.mark.parametrize(
    "path",
    [
        "src/protean/cli/a.py",
        "src/protean/mcp/a.py",
        "src/protean/server/observatory/a.py",
        "src/protean/dx/pack/skills/a/check.py",
    ],
)
def test_a_docstring_that_users_see_needs_the_full_suite(
    tmp_path: Path, path: str
) -> None:
    after = MODULE.replace("Add the items.", "Return the sum.")

    assert _classify(tmp_path, {path: MODULE}, {path: after})["docs-only"] == "false"


@pytest.mark.parametrize("encoding", ["utf-8", "latin-1"])
def test_a_changed_encoding_line_needs_the_full_suite(
    tmp_path: Path, encoding: str
) -> None:
    path = "src/protean/core/a.py"
    before = '# coding: utf-8\nNAME = "café"\n'
    after = before.replace("utf-8", "latin-1")
    _git(tmp_path, "init")
    _commit(tmp_path, {path: before})
    (tmp_path / path).write_text(after, encoding=encoding)
    _commit(tmp_path, {})

    assert _run(tmp_path)["docs-only"] == "false"


def test_a_deleted_source_or_test_file_needs_the_full_suite(tmp_path: Path) -> None:
    before: Files = {"src/protean/a.py": MODULE, "tests/a/test_a.py": MODULE}

    for number, path in enumerate(before):
        repo = tmp_path / str(number)
        repo.mkdir()
        assert _classify(repo, before, {path: None})["docs-only"] == "false"


@pytest.mark.parametrize("fragment", [{}, {"changes/1.fixed.md": "x"}])
def test_a_change_of_only_tests_needs_the_full_suite(
    tmp_path: Path, fragment: Files
) -> None:
    result = _classify(tmp_path, {}, {"tests/entity/test_a.py": "x = 1\n", **fragment})

    assert result == {"docs-only": "false", "tests": "", "adapters": "false"}


def test_a_guide_entry_with_a_test_is_docs_only(tmp_path: Path) -> None:
    result = _classify(
        tmp_path,
        {},
        {"tests/entity/test_a.py": "x = 1\n", "changes/migration/v0-19/a.md": "x"},
    )

    assert result == {
        "docs-only": "true",
        "tests": "tests/entity/test_a.py",
        "adapters": "false",
    }


def test_changed_test_files_are_listed_for_the_docs_lane(tmp_path: Path) -> None:
    result = _classify(
        tmp_path,
        {"tests/entity/test_b.py": "x = 1\n"},
        {
            "docs/a.md": "x",
            "tests/entity/test_b.py": "x = 2\n",
            "tests/test_a.py": "x = 1\n",
            "tests/docs/test_c.py": "x = 1\n",
        },
    )

    assert result == {
        "docs-only": "true",
        "tests": "tests/entity/test_b.py tests/test_a.py",
        "adapters": "false",
    }


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("tests/entity/test_a.py", "pytestmark = pytest.mark.basic_storage\n"),
        ("tests/entity/test_a.py", "@pytest.mark.redis\ndef test_a(): ...\n"),
        ("tests/adapters/broker/test_a.py", "x = 1\n"),
        ("tests/conformance/cache/test_a.py", "x = 1\n"),
    ],
)
def test_a_changed_adapter_test_asks_for_the_adapter_legs(
    tmp_path: Path, path: str, text: str
) -> None:
    result = _classify(tmp_path, {}, {"docs/a.md": "x", path: text})

    assert result == {"docs-only": "true", "tests": path, "adapters": "true"}


def test_every_adapter_marker_of_the_manifest_is_known() -> None:
    manifest = tomllib.loads(
        (SCRIPT.parents[1] / "tests" / "adapters.toml").read_text(encoding="utf-8")
    )
    markers = {
        marker
        for adapter in manifest["adapters"].values()
        for marker in adapter.get("markers", [])
    }
    pattern = SCRIPT.read_text(encoding="utf-8")

    assert markers
    assert [m for m in sorted(markers) if m not in pattern] == []
