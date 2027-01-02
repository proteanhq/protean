"""Check what ``scripts/typecheck_docs.py`` reports for the trees in ``typecheck_docs``.

A line of a tree that a checker must report carries ``# expect:`` and the
checker's code.
"""

import configparser
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from scripts import typecheck_docs
from scripts.typecheck_docs import (
    CheckError,
    Workspace,
    check_comments,
    check_coverage,
    parse_pyright_report,
    render,
    source_module,
    split_page,
)
from tests.docs.support import REPO_ROOT
from tests.support.snippets import include_expander, load_blocks

pytestmark = pytest.mark.no_test_domain

TREES = Path(__file__).parent / "typecheck_docs"
CLEAN = TREES / "clean"
WRONG = TREES / "wrong"
SPLIT = TREES / "split" / "page.md"

needs_pyright = pytest.mark.skipif(
    shutil.which("pyright") is None, reason="pyright is not installed"
)

_FINDING = re.compile(r"^(.+?):(\d+): (mypy|pyright): .*\[([\w-]+)\]$")


def _run(docs_src: Path, docs: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "typecheck_docs.py"),
            "--docs-src",
            str(docs_src),
            "--docs",
            str(docs),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=REPO_ROOT,
    )


def _found(stdout: str, checker: str) -> set[tuple[str, int, str]]:
    matches = [_FINDING.match(line) for line in stdout.splitlines()]
    return {(m[1], int(m[2]), m[4]) for m in matches if m and m[3] == checker}


def _expected(checker: str) -> set[tuple[str, int, str]]:
    """Return the marked lines of the wrong tree, and the include of a wrong one."""
    found = set()
    for path in [*WRONG.rglob("*.py"), *WRONG.rglob("*.md")]:
        name = str(path.relative_to(REPO_ROOT))
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            _, _, marks = line.partition("# expect: ")
            codes = dict(mark.split("=") for mark in marks.split())
            if '"guides/second/001.py:use"' in line:
                codes = {"mypy": "arg-type", "pyright": "reportArgumentType"}
            if checker in codes:
                found.add((name, number, codes[checker]))
    return found


@pytest.fixture(scope="module")
def wrong() -> subprocess.CompletedProcess[str]:
    return _run(WRONG / "docs_src", WRONG / "docs")


def _modules(page: Path):
    blocks = load_blocks(page, include_expander([]))
    return blocks, split_page(page, "m", blocks)


@needs_pyright
class TestRun:
    def test_a_tree_with_no_wrong_line_passes(self):
        result = _run(CLEAN / "docs_src", CLEAN / "docs")

        assert result.stdout == "mypy: 0 errors\npyright: 0 errors\n"
        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("checker", ["mypy", "pyright"])
    def test_each_wrong_line_is_reported_at_its_docs_line(self, wrong, checker):
        expected = _expected(checker)

        assert len(expected) > 1
        assert _found(wrong.stdout, checker) == expected
        assert f"{checker}: {len(expected)} errors" in wrong.stdout
        assert wrong.returncode == 1

    @pytest.mark.parametrize("checker", ["mypy", "pyright"])
    def test_an_error_of_one_checker_fails_the_run(self, checker):
        result = _run(TREES / f"{checker}_only" / "docs_src", TREES / "empty")
        other = "pyright" if checker == "mypy" else "mypy"

        assert f"{checker}: 1 errors" in result.stdout
        assert f"{other}: 0 errors" in result.stdout
        assert result.returncode == 1

    def test_a_released_migration_example_is_skipped(self, wrong):
        assert list(WRONG.glob("docs_src/reference/migration/v0-15/old/*.py"))
        assert "v0-15" not in wrong.stdout


class TestSplit:
    def test_a_new_module_starts_at_a_domain_and_at_a_redeclared_class(self):
        blocks, modules = _modules(SPLIT)

        assert [(m.name, m.segment, m.blocks) for m in modules] == [
            ("m__1", 1, [blocks[0]]),
            ("m__2", 1, [blocks[1]]),
            ("m__3", 2, [blocks[2]]),
            ("m__4", 2, [blocks[3]]),
        ]

    def test_an_earlier_module_of_the_same_domain_comes_before_protean(self):
        _, modules = _modules(SPLIT)

        assert source_module("Repository", modules[1], modules) is modules[0]
        assert source_module("Repository", modules[2], modules) is None

    def test_a_plain_name_comes_from_an_earlier_module_then_a_later_one(self):
        _, modules = _modules(SPLIT)

        assert source_module("LIMIT", modules[2], modules) is modules[0]
        assert source_module("later", modules[2], modules) is modules[3]

    def test_domain_never_comes_from_the_module_of_an_earlier_domain(self):
        _, modules = _modules(SPLIT)

        assert source_module("domain", modules[1], modules) is modules[0]
        assert source_module("domain", modules[2], modules) is None

    def test_each_rendered_line_has_its_page_line(self):
        _, modules = _modules(SPLIT)
        page = SPLIT.read_text().splitlines()

        text, page_lines = render(modules[0], modules)
        lines = text.splitlines()
        own = [
            (line, page[number - 1])
            for line, number in zip(lines, page_lines, strict=True)
            if number != modules[0].blocks[0].line
        ]

        assert lines[0] == "from __future__ import annotations"
        assert ("LIMIT = 1", "LIMIT = 1") in own
        assert all(line == page_line for line, page_line in own)

    def test_a_fragment_is_in_no_module(self):
        blocks, modules = _modules(WRONG / "docs" / "declared-earlier.md")

        assert [block.fragment for block in blocks] == [False, False, True]
        assert [m.blocks for m in modules] == [blocks[:2]]
        check_coverage(SPLIT, blocks, modules)

    def test_a_block_in_no_module_raises_with_its_page_and_line(self):
        blocks, modules = _modules(SPLIT)

        with pytest.raises(CheckError) as exc:
            check_coverage(SPLIT, blocks, modules[1:])

        assert str(exc.value) == (
            f"{SPLIT}:{blocks[0].line}: the block is in 0 modules, expected 1"
        )

    def test_a_block_in_two_modules_raises_with_its_page_and_line(self):
        blocks, modules = _modules(SPLIT)

        with pytest.raises(CheckError) as exc:
            check_coverage(SPLIT, blocks, [*modules, modules[1]])

        assert str(exc.value) == (
            f"{SPLIT}:{blocks[1].line}: the block is in 2 modules, expected 1"
        )


def _main(docs_src: Path, docs: Path) -> int:
    return typecheck_docs.main(["--docs-src", str(docs_src), "--docs", str(docs)])


class TestComments:
    @pytest.mark.parametrize(
        "comment",
        [
            "# type: ignore",
            "#type:ignore",
            "# type: ignore[]",
            "# pyright: ignore",
            "# type: ignore[arg-type]  # pyright: ignore",
            "# mypy: ignore-errors",
            "# pyright: basic",
            "# pyright: reportArgumentType=false",
        ],
    )
    def test_a_comment_that_names_no_error_raises(self, comment):
        with pytest.raises(CheckError, match=r"^page\.md:7: name the error"):
            check_comments(Path("page.md"), [(6, "total = 1"), (7, comment)])

    @pytest.mark.parametrize(
        "comment",
        [
            "# type: ignore[arg-type]",
            "# pyright: ignore[reportArgumentType]",
            "# type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]",
        ],
    )
    def test_a_comment_with_a_code_passes(self, comment):
        check_comments(Path("page.md"), [(1, comment)])

    def test_the_script_refuses_one_in_a_file_and_in_a_page(self, capsys):
        tree = TREES / "broad_comments"

        assert _main(tree / "docs_src", TREES / "empty") == 2
        assert f"{tree / 'docs_src' / 'order.py'}:8: " in capsys.readouterr().err
        assert _main(CLEAN / "docs_src", tree / "docs") == 2
        assert f"{tree / 'docs' / 'page.md'}:4: " in capsys.readouterr().err


class TestNoReport:
    """A checker that did not read every file never counts as a pass."""

    @pytest.mark.parametrize("missing", ["docs_src", "docs"])
    def test_a_folder_that_does_not_exist_exits_2(self, tmp_path, capsys, missing):
        folders = {"docs_src": CLEAN / "docs_src", "docs": CLEAN / "docs"}
        folders[missing] = tmp_path / "none"

        assert _main(**folders) == 2
        assert f"{tmp_path / 'none'} is not a folder" in capsys.readouterr().err

    def test_two_pages_with_one_module_name_exit_2(self, capsys):
        folder = TREES / "collision"

        assert _main(CLEAN / "docs_src", folder) == 2
        error = capsys.readouterr().err
        assert str(folder / "a-b" / "page.md") in error
        assert str(folder / "a_b" / "page.md") in error

    def test_two_packages_with_one_name_exit_2(self, capsys):
        assert _main(TREES / "two_packages", TREES / "empty") == 2
        assert "a/shop and b/shop" in capsys.readouterr().err

    def test_a_block_that_the_split_drops_exits_2(self, capsys, monkeypatch):
        split = typecheck_docs.split_page
        monkeypatch.setattr(
            typecheck_docs, "split_page", lambda *args: split(*args)[:-1]
        )

        assert _main(CLEAN / "docs_src", CLEAN / "docs") == 2
        assert "the block is in 0 modules" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "returncode, count, message",
        [
            (0, "no issues found in 1 source file", "mypy read 1 of "),
            (1, "checked 99 source files", "mypy failed with no error line"),
        ],
    )
    def test_a_mypy_report_that_cannot_be_right_raises(
        self, tmp_path, monkeypatch, returncode, count, message
    ):
        workspace = Workspace(tmp_path, CLEAN / "docs_src", CLEAN / "docs")
        finished = subprocess.CompletedProcess([], returncode, f"{count}\n", "")
        fake = SimpleNamespace(run=lambda *args, **kwargs: finished)
        monkeypatch.setattr(typecheck_docs, "subprocess", fake)

        with pytest.raises(CheckError, match=f"^{message}"):
            typecheck_docs.run_mypy(workspace, tmp_path)

    def test_a_block_that_does_not_parse_exits_2_and_names_its_line(self, capsys):
        folder = TREES / "unparseable"

        code = typecheck_docs.main(
            ["--docs-src", str(CLEAN / "docs_src"), "--docs", str(folder)]
        )

        assert code == 2
        assert f"{folder / 'page.md'}:4: invalid syntax" in capsys.readouterr().err

    def test_mypy_that_stops_at_a_file_raises(self, tmp_path):
        docs_src, docs, scratch = (tmp_path / n for n in ("docs_src", "docs", "run"))
        for folder in (docs_src, docs, scratch):
            folder.mkdir()
        (docs_src / "broken.py").write_text("(\n")
        workspace = Workspace(scratch, docs_src, docs)

        with pytest.raises(CheckError, match="^mypy did not finish"):
            typecheck_docs.run_mypy(workspace, scratch)

    def test_a_missing_pyright_raises(self, tmp_path, monkeypatch):
        workspace = Workspace(tmp_path, CLEAN / "docs_src", CLEAN / "docs")
        monkeypatch.setenv("PATH", "")

        with pytest.raises(CheckError, match="^pyright is not on PATH$"):
            typecheck_docs.run_pyright(workspace, tmp_path)

    @needs_pyright
    def test_pyright_that_reads_too_few_files_raises(self, tmp_path):
        workspace = Workspace(tmp_path, CLEAN / "docs_src", CLEAN / "docs")
        read = len(workspace.sources) + len(workspace.page_modules())
        workspace.page_modules()[0].unlink()

        with pytest.raises(CheckError) as exc:
            typecheck_docs.run_pyright(workspace, tmp_path)

        assert str(exc.value) == f"pyright read {read - 1} of {read} files"

    def test_a_pyright_report_is_found_after_other_text(self):
        report = '{"generalDiagnostics": [], "summary": {"filesAnalyzed": 1}}'

        assert parse_pyright_report(f"Installing {{node}}\n{report}\n") == {
            "generalDiagnostics": [],
            "summary": {"filesAnalyzed": 1},
        }
        assert parse_pyright_report("Installing {node}\n") is None


def test_a_page_on_the_allowlist_is_in_no_module(tmp_path, monkeypatch):
    monkeypatch.setattr(typecheck_docs, "ALLOWLIST", frozenset({"page.md"}))

    workspace = Workspace(tmp_path, CLEAN / "docs_src", TREES / "unparseable")

    assert workspace.page_modules() == []
    assert workspace.copied_sources()


def test_the_page_runners_import_folder_is_under_the_docs_src_folder(tmp_path):
    workspace = Workspace(tmp_path, CLEAN / "docs_src", TREES / "empty")

    assert workspace.import_folders() == [
        CLEAN / "docs_src" / "guides" / "getting-started" / "tutorial"
    ]


def test_the_docs_check_loads_no_plugin_and_the_project_config_loads_it():
    docs_config = configparser.ConfigParser()
    docs_config.read(typecheck_docs.MYPY_CONFIG)
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())

    assert docs_config.has_section("mypy")
    assert not docs_config.has_option("mypy", "plugins")
    assert docs_config["mypy"]["python_version"] == "3.12"
    assert docs_config.getboolean("mypy", "warn_unreachable")
    pyright_config = json.loads(typecheck_docs.PYRIGHT_CONFIG.read_text())
    assert pyright_config["pythonVersion"] == "3.12"
    assert pyright_config["typeCheckingMode"] == "standard"
    assert project["tool"]["mypy"]["plugins"] == ["protean.ext.mypy_plugin"]


def test_ci_runs_the_check_on_every_pull_request():
    workflow = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    job = jobs["typecheck-docs"]

    # `run` is false only on a scheduled run with no new commit. A condition on
    # `docs-only` would skip the check on the PRs that change the examples.
    assert job["needs"] == "changes"
    assert job["if"] == "needs.changes.outputs.run == 'true'"
    assert "|| 'true'" in jobs["changes"]["outputs"]["run"]
    assert all("continue-on-error" not in part for part in [job, *job["steps"]])
    assert job["steps"][-1]["run"] == "uv run python scripts/typecheck_docs.py"
    assert all("if" not in step for step in job["steps"])
    assert [s.get("run") for s in job["steps"][:-1]] == [
        s.get("run") for s in jobs["mypy"]["steps"][:-1]
    ]
    assert "typecheck-docs" in jobs["report-main-failure"]["needs"]


def test_the_type_checking_page_opens_with_a_setup_that_needs_no_plugin():
    page = (REPO_ROOT / "docs/reference/type-checking/index.md").read_text()
    opening, _, _ = page.partition("\n## ")
    setups = [
        tomllib.loads(block)["tool"]
        for block in re.findall(r"```toml\n(.*?)```", opening, re.DOTALL)
    ]

    assert [list(setup) for setup in setups] == [["mypy"], ["pyright"]]
    assert "plugins" not in setups[0]["mypy"]
    assert "needs no plugin" in opening
    assert "is an optional aid" in opening
