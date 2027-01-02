"""Build the maps of a small project with `scripts/test_map.py` and read them back."""

import codecs
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from protean.cli._test_maps import OUTSIDE_FUNCTIONS, TestMaps
from tests.support.affected_project import copy_project, git

pytestmark = pytest.mark.no_test_domain

REPO_ROOT = Path(__file__).resolve().parents[1]

STAGES = "tests/stages_test.py"
READS = "tests/reads_test.py"
SHOP = "tests/test_shop.py"
MARKET = "tests/test_market.py"


def _build_map(repo: Path) -> subprocess.CompletedProcess[str]:
    script = REPO_ROOT / "scripts" / "test_map.py"
    return subprocess.run(
        [sys.executable, str(script), "--repo", str(repo), "-n", "2"],
        check=False,
        capture_output=True,
        text=True,
        # An outer run's coverage settings would measure the builder itself.
        env={k: v for k, v in os.environ.items() if not k.startswith("COVERAGE_")},
        timeout=180,
    )


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("mapped") / "repo"
    copy_project(root)
    # Python accepts a source file that starts with a byte order mark.
    helpers = root / "tests" / "helpers.py"
    helpers.write_bytes(codecs.BOM_UTF8 + helpers.read_bytes())
    git(root, "commit", "-q", "-a", "-m", "Add a byte order mark")
    result = _build_map(root)
    assert result.returncode == 0, result.stdout + result.stderr
    return root


@pytest.fixture
def checkout(repo: Path, tmp_path: Path) -> Path:
    """Return a second checkout of the repo, which a test can change and build."""
    git(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "checkout"))
    return tmp_path / "checkout"


@pytest.fixture
def maps(repo: Path) -> TestMaps:
    return TestMaps(repo / ".test-map")


def test_both_maps_record_the_commit(repo: Path, maps: TestMaps):
    assert maps.revision == git(repo, "rev-parse", "HEAD")


def test_the_build_leaves_only_the_maps(repo: Path):
    assert sorted(p.name for p in (repo / ".test-map").iterdir()) == [
        "coverage.json",
        "reads.json",
    ]


@pytest.mark.parametrize(
    ("path", "function", "tests"),
    [
        ("src/protean/shop.py", "Basket.weight", {f"{SHOP}::TestBasket::test_weight"}),
        ("src/protean/shop.py", "discount", {f"{SHOP}::test_discount"}),
        ("src/protean/shop.py", "Basket.total", {f"{SHOP}::test_total"}),
        ("src/protean/shop.py", "never_run", set()),
        ("tests/helpers.py", "helper", {f"{SHOP}::test_helper"}),
        ("docs_src/example.py", "example", {f"{SHOP}::test_example"}),
        (
            "src/protean/stages.py",
            "count_stalls",
            {f"{MARKET}::test_first_in_market", f"{MARKET}::test_second_in_market"},
        ),
        ("src/protean/stages.py", "open_till", {f"{STAGES}::test_till"}),
        ("src/protean/stages.py", "close_till", {f"{STAGES}::test_till"}),
        (
            "src/protean/child.py",
            "run_in_child",
            {f"{STAGES}::test_subprocess", f"{STAGES}::test_fork_server"},
        ),
        ("src/protean/child.py", "leave_at_once", {f"{STAGES}::test_hard_exit"}),
        ("tests/script.py", "main", {f"{STAGES}::test_script_under_tests"}),
    ],
)
def test_a_function_maps_to_the_tests_that_ran_it(
    maps: TestMaps, path: str, function: str, tests: set[str]
):
    assert maps.tests_that_ran(path, function) == tests


@pytest.mark.parametrize("function", ["open_shop", "close_shop", "open_street"])
def test_a_shared_fixture_maps_to_every_test_that_used_it(
    maps: TestMaps, function: str
):
    assert maps.tests_that_ran("src/protean/stages.py", function) == {
        f"{STAGES}::test_first_in_shop",
        f"{STAGES}::test_second_in_shop",
    }


@pytest.mark.parametrize(
    ("path", "tests"),
    [
        (
            "docs/page.md",
            [f"{READS}::test_reads_a_page", f"{STAGES}::test_fork_server"],
        ),
        ("docs/child.md", [f"{STAGES}::test_subprocess"]),
        ("src/protean/page.html", [f"{STAGES}::test_template"]),
        (
            "docs/shared.md",
            [f"{STAGES}::test_first_in_shop", f"{STAGES}::test_second_in_shop"],
        ),
        ("tests/shop.toml", [f"{READS}::test_reads_a_config_by_relative_path"]),
        ("tests/helpers.py", [f"{READS}::test_reads_a_helper_as_text"]),
    ],
)
def test_a_file_maps_to_the_tests_that_opened_it(
    maps: TestMaps, path: str, tests: list[str]
):
    assert maps.readers[path] == tests


@pytest.mark.parametrize(
    "path", ["docs/unread.md", "src/protean/shop.py", "tests/script.py"]
)
def test_the_file_read_map_leaves_out_writes_and_code_that_only_ran(
    maps: TestMaps, path: str
):
    assert path not in maps.readers


@pytest.mark.parametrize("name", ["coverage.json", "reads.json"])
def test_the_maps_hold_no_path_outside_the_repo(repo: Path, name: str):
    text = (repo / ".test-map" / name).read_text(encoding="utf-8")

    assert "tests/stages_test.py" in text
    assert str(repo) not in text
    assert '"/' not in text


def test_a_failing_test_leaves_no_maps(repo: Path, checkout: Path):
    shutil.copytree(repo / ".test-map", checkout / ".test-map")
    stages = checkout / STAGES
    text = stages.read_text(encoding="utf-8")
    stages.write_text(text.replace('till == "open"', "not till"), encoding="utf-8")
    git(checkout, "commit", "-q", "-a", "-m", "Break a test")

    result = _build_map(checkout)

    assert result.returncode == 1
    assert "the core suite exited 1" in result.stderr
    assert list((checkout / ".test-map").iterdir()) == []


def test_a_change_during_the_run_leaves_no_maps(checkout: Path):
    stages = checkout / STAGES
    text = stages.read_text(encoding="utf-8")
    # No test reads the text of this page. Another worker could read a page that
    # `write_text` has emptied and not yet filled.
    write = '(ROOT / "docs" / "unread.md").write_text("# New")'
    stages.write_text(text.replace("    pass\n", f"    {write}\n"), encoding="utf-8")
    git(checkout, "commit", "-q", "-a", "-m", "Change a file in a test")

    result = _build_map(checkout)

    assert result.returncode == 1
    assert "the working tree has changes" in result.stderr
    assert list((checkout / ".test-map").iterdir()) == []


def test_a_moved_head_leaves_no_maps(checkout: Path):
    stages = checkout / STAGES
    text = stages.read_text(encoding="utf-8")
    # A commit needs a git identity, which a CI runner does not have.
    cmd = 'subprocess.run(["git", "reset", "-q", "--soft", "HEAD~1"], check=True)'
    stages.write_text(text.replace("    pass\n", f"    {cmd}\n"), encoding="utf-8")
    git(checkout, "commit", "-q", "-a", "-m", "Move HEAD in a test")
    git(checkout, "commit", "-q", "--allow-empty", "-m", "Same files")

    result = _build_map(checkout)

    assert result.returncode == 1
    assert "HEAD moved while the suite ran" in result.stderr
    assert list((checkout / ".test-map").iterdir()) == []


def test_a_suite_with_no_tests_leaves_no_maps(checkout: Path):
    git(checkout, "rm", "-q", STAGES, SHOP, READS, MARKET)
    git(checkout, "commit", "-q", "-m", "Remove the tests")

    result = _build_map(checkout)

    assert result.returncode == 1
    assert "the core suite exited 5" in result.stderr


def test_code_outside_functions_maps_to_the_tests_that_ran_it(maps: TestMaps):
    tests = maps.tests_that_ran("src/protean/child.py", OUTSIDE_FUNCTIONS)

    assert f"{STAGES}::test_subprocess" in tests
    assert "" not in tests


def test_a_fixture_requested_by_name_maps_to_every_test_that_used_it(maps: TestMaps):
    assert maps.tests_that_ran("src/protean/stages.py", "open_stall") == {
        f"{MARKET}::test_first_in_market",
        f"{MARKET}::test_second_in_market",
    }


def test_a_changed_working_tree_stops_the_build(repo: Path):
    extra = repo / "extra.txt"
    extra.touch()
    try:
        result = _build_map(repo)
    finally:
        extra.unlink()

    assert result.returncode == 1
    assert "the working tree has changes, commit them first" in result.stderr
