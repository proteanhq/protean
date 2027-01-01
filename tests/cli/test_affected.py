import codecs
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from protean.cli import app
from protean.cli._affected import (
    CollectionError,
    FullSuite,
    Selection,
    UnknownRevisionError,
    select_tests,
)
from protean.cli._map_download import DownloadError, _gh
from protean.cli._test_maps import (
    COVERAGE_MAP,
    OUTSIDE_FUNCTIONS,
    READS_MAP,
    TestMaps,
    write_coverage_map,
    write_reads_map,
)
from tests.support.affected_project import copy_project, git

FAKE_GH = Path(__file__).parent / "affected_project" / "bin"

pytestmark = pytest.mark.no_test_domain

SHOP = "src/protean/shop.py"
TESTS = "tests/test_shop.py"
READS = "tests/reads_test.py"

TOTAL = f"{TESTS}::test_total"
WEIGHT = f"{TESTS}::TestBasket::test_weight"
DISCOUNT = f"{TESTS}::test_discount"
NOT_READ = "no test in the maps read it"
NEW = "it is new, and no test in the maps reads 50 files next to it"
NEWER = "it is newer than the maps, and no test in the maps reads 50 files next to it"
FIFTY = f"{READS}::test_reads_fifty_pages"
PYTEST_CONFIGS = ["pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini"]
SHOP_TESTS = {
    TOTAL,
    WEIGHT,
    DISCOUNT,
    f"{TESTS}::test_helper",
    f"{TESTS}::test_example",
}


class Project:
    """A copy of the small project in a git repo, with maps written by hand."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.map_dir = root / ".test-map"

    def git(self, *args: str) -> str:
        return git(self.root, *args)

    def commit(self) -> str:
        self.git("add", "--all")
        self.git("commit", "-q", "--allow-empty", "-m", "Change")
        return self.git("rev-parse", "HEAD")

    def edit_file(self, path: str, old: str, new: str) -> None:
        text = (self.root / path).read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{old!r} is not in {path} exactly once"
        (self.root / path).write_text(text.replace(old, new), encoding="utf-8")

    def remove_lines(self, path: str, first: str, count: int) -> None:
        lines = (self.root / path).read_text(encoding="utf-8").splitlines(True)
        start = next(n for n, line in enumerate(lines) if line.startswith(first))
        del lines[start : start + count]
        (self.root / path).write_text("".join(lines), encoding="utf-8")

    def change_file(self, path: str, change: str) -> None:
        """Edit, delete or untrack a file."""
        match change:
            case "edit":
                self.put_file(path, "changed\n")
            case "delete":
                (self.root / path).unlink()
            case "untrack":
                self.git("rm", "-q", "--cached", path)

    def put_file(self, path: str, text: str = "") -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text, encoding="utf-8")

    def write_maps(self, map_dir: Path | None = None) -> None:
        """Write the maps of the current commit."""
        map_dir = map_dir or self.map_dir
        revision = self.git("rev-parse", "HEAD")
        functions = {
            SHOP: {
                # One test also runs the code outside the functions, as a test
                # that imports the file does.
                TOTAL: {OUTSIDE_FUNCTIONS, "Basket.total"},
                WEIGHT: {"Basket.weight"},
                DISCOUNT: {"discount"},
            },
            "tests/helpers.py": {f"{TESTS}::test_helper": {"helper"}},
        }
        pages = [f"pages/{number:02}.txt" for number in range(50)]
        readers = {page: [f"{READS}::test_reads_fifty_pages"] for page in pages}
        for page in pages[:49]:
            readers[page].append(f"{READS}::test_reads_forty_nine_pages")
        readers["docs/page.md"] = [f"{READS}::test_reads_a_page"]
        map_dir.mkdir(exist_ok=True)
        write_coverage_map(map_dir, revision, functions.items())
        write_reads_map(map_dir, revision, readers)

    def write_reads(self, revision: str, readers: dict[str, list[str]]) -> None:
        """Write maps in which the tests only read files."""
        write_coverage_map(self.map_dir, revision, [])
        write_reads_map(self.map_dir, revision, readers)

    def select(self, base: str = "HEAD") -> Selection | FullSuite:
        return select_tests(self.root, base, self.map_dir)

    def selected(self, base: str = "HEAD") -> set[str]:
        selection = self.select(base)
        assert isinstance(selection, Selection), selection
        return set(selection.tests)

    def reason(self, base: str = "HEAD") -> str:
        selection = self.select(base)
        assert isinstance(selection, FullSuite), selection
        return selection.reason


@pytest.fixture(autouse=True)
def child_pytest(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let a child `pytest` start from this environment, with no outer settings."""
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    for name in ("PYTEST_ADDOPTS", "PYTEST_XDIST_WORKER"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    root = tmp_path / "repo"
    copy_project(root)
    project = Project(root)
    project.write_maps()
    return project


class TestSharedFiles:
    @pytest.mark.parametrize(
        "path",
        [
            "pyproject.toml",
            *PYTEST_CONFIGS,
            "uv.lock",
            "tests/adapters.toml",
            "tests/shared.py",
            "tests/conftest.py",
            "tests/cli/conftest.py",
            "tests/support/tools.py",
        ],
    )
    def test_a_shared_file_needs_the_full_suite(self, project: Project, path: str):
        project.put_file(path, "# changed\n")

        assert project.reason() == f"{path} can affect every test"

    @pytest.mark.parametrize("change", ["edit", "delete", "untrack"])
    def test_a_pytest_config_file_in_the_base_needs_the_full_suite(
        self, project: Project, change: str
    ):
        project.put_file("pytest.ini", "[pytest]\n")
        project.commit()
        project.change_file("pytest.ini", change)

        assert project.reason() == "pytest.ini can affect every test"

    def test_a_pytest_config_file_in_another_folder_is_not_shared(
        self, project: Project
    ):
        paths = [
            f"{folder}/{name}"
            for folder in ("docs", "tests")
            for name in PYTEST_CONFIGS
        ]
        for path in paths:
            project.put_file(path, "[pytest]\n")

        assert project.select() == Selection({}, dict.fromkeys(paths, NEW))

    def test_a_data_file_in_the_support_folder_is_not_shared(self, project: Project):
        project.put_file("tests/support/data.json", "{}")

        assert project.selected() == set()


class TestTestFiles:
    def test_a_changed_test_file_selects_every_test_in_it(self, project: Project):
        project.edit_file(TESTS, "discount(3) == 2", "discount(4) == 3")

        assert project.select() == Selection(
            dict.fromkeys(sorted(SHOP_TESTS), "in a changed test file")
        )

    def test_a_new_test_file_selects_every_test_in_it(self, project: Project):
        shutil.copyfile(project.root / TESTS, project.root / "tests" / "test_new.py")

        assert project.selected() == {
            test.replace("test_shop", "test_new") for test in SHOP_TESTS
        }

    def test_a_test_file_newer_than_the_maps_is_always_selected(self, project: Project):
        shutil.copyfile(project.root / TESTS, project.root / "tests" / "test_new.py")
        base = project.commit()
        project.edit_file(SHOP, "price - 1", "price - 2")

        assert project.selected(base) == {DISCOUNT} | {
            test.replace("test_shop", "test_new") for test in SHOP_TESTS
        }

    def test_a_deleted_test_file_needs_the_full_suite(self, project: Project):
        (project.root / TESTS).unlink()

        assert project.reason() == f"{TESTS} was deleted"

    def test_a_test_file_pytest_ignores_needs_the_full_suite(self, project: Project):
        path = "tests/ignored/test_ignored.py"
        project.edit_file(path, "raise AssertionError", "return")

        assert (
            project.reason()
            == f"no test in the maps ran test_never_collected in {path}"
        )

    def test_a_test_file_that_does_not_import_stops_the_selection(
        self, project: Project
    ):
        project.edit_file(TESTS, "import shop", "import missing_module")

        with pytest.raises(CollectionError, match="missing_module"):
            project.select()

    def test_a_test_removed_since_the_maps_is_left_out(self, project: Project):
        project.edit_file(TESTS, "def test_discount(", "def test_renamed(")
        base = project.commit()
        project.edit_file(SHOP, "price - 1", "price - 2")

        assert "no test in the maps ran discount" in project.reason(base)

    @pytest.mark.parametrize("name", ["tests.py", "shop_test.py"])
    def test_every_name_pytest_collects_counts_as_a_test_file(
        self, project: Project, name: str
    ):
        shutil.copyfile(project.root / TESTS, project.root / "tests" / name)

        assert project.selected() == {
            test.replace("test_shop.py", name) for test in SHOP_TESTS
        }

    def test_a_new_test_file_also_selects_the_tests_that_scan_its_folder(
        self, project: Project
    ):
        files = [f"tests/data/{number:02}.txt" for number in range(50)]
        revision = project.git("rev-parse", "HEAD")
        write_reads_map(project.map_dir, revision, {file: [TOTAL] for file in files})
        shutil.copyfile(project.root / TESTS, project.root / "tests" / "test_new.py")

        selection = project.select()

        assert isinstance(selection, Selection)
        assert selection.tests[TOTAL] == (
            "reads 50 or more files in tests/, as tests/test_new.py is new"
        )
        assert selection.tests.keys() == {TOTAL} | {
            test.replace("test_shop.py", "test_new.py") for test in SHOP_TESTS
        }


class TestDoctests:
    """Pytest also collects the doctests of files that are no test files."""

    HELPERS = "tests/helpers.py"
    DOCTEST = f"{HELPERS}::tests.helpers.helper"

    def _add_doctest(self, project: Project) -> None:
        project.edit_file(
            self.HELPERS, "    return", '    """\n    >>> 1\n    1\n    """\n    return'
        )

    def test_a_changed_docstring_selects_the_doctest_in_it(self, project: Project):
        self._add_doctest(project)

        selection = project.select()

        assert isinstance(selection, Selection)
        assert list(selection.tests) == [self.DOCTEST]

    def test_changed_code_also_selects_the_tests_that_ran_it(self, project: Project):
        self._add_doctest(project)
        project.commit()
        project.write_maps()
        project.edit_file(self.HELPERS, "    return", "    pass\n    return")

        assert project.selected() == {self.DOCTEST, f"{TESTS}::test_helper"}

    GUIDE = "tests/guide.rst"
    GUIDE_DOCTEST = f"{GUIDE}::guide.rst"

    def test_a_text_file_no_test_read_selects_its_doctests(self, project: Project):
        project.put_file(self.GUIDE, ">>> 1\n1\n")
        project.commit()
        project.write_maps()
        project.put_file(self.GUIDE, ">>> 2\n2\n")

        assert project.select() == Selection(
            {self.GUIDE_DOCTEST: "in a changed test file"}
        )

    def test_a_text_file_also_selects_the_tests_that_read_it(self, project: Project):
        project.put_file(self.GUIDE, ">>> 1\n1\n")
        project.write_reads(project.commit(), {self.GUIDE: [TOTAL]})
        project.put_file(self.GUIDE, ">>> 2\n2\n")

        assert project.selected() == {self.GUIDE_DOCTEST, TOTAL}

    def test_a_new_text_file_also_selects_the_tests_that_scan_its_folder(
        self, project: Project
    ):
        readers = {f"tests/{number}.txt": [FIFTY] for number in range(50)}
        project.write_reads(project.git("rev-parse", "HEAD"), readers)
        project.put_file(self.GUIDE, ">>> 1\n1\n")

        assert project.selected() == {self.GUIDE_DOCTEST, FIFTY}


class TestRemovedTests:
    """A test that was removed since the maps were built is never selected."""

    @pytest.mark.parametrize(
        ("test", "path", "reason"),
        [
            (
                "test_reads_a_page",
                "docs/page.md",
                "the tests that read it were removed",
            ),
            ("test_reads_fifty_pages", "pages/new.txt", NEW),
        ],
    )
    def test_a_reader_is_left_out(
        self, project: Project, test: str, path: str, reason: str
    ):
        project.edit_file(READS, f"def {test}(", "def test_renamed(")
        base = project.commit()
        project.put_file(path, "changed\n")

        selection = project.select(base)

        assert isinstance(selection, Selection)
        assert f"{READS}::{test}" not in selection.tests
        assert f"{READS}::test_renamed" in selection.tests
        assert selection.files_without_tests == {path: reason}

    def test_a_test_that_loads_a_file_is_left_out(self, project: Project):
        project.edit_file(TESTS, "def test_weight(", "def test_renamed(")
        base = project.commit()
        project.edit_file(SHOP, "import math", "import math, os")

        assert project.select(base).tests[DISCOUNT].startswith(f"loads {SHOP}")


class TestAddedFiles:
    def test_a_new_file_selects_the_tests_that_read_fifty_files_beside_it(
        self, project: Project
    ):
        project.put_file("pages/deep/new.txt")

        assert project.selected() == {f"{READS}::test_reads_fifty_pages"}

    def test_a_new_python_file_selects_the_tests_that_scan_its_folder(
        self, project: Project
    ):
        project.put_file("pages/new.py")

        assert project.selected() == {FIFTY}

    def test_a_new_python_file_no_test_scans_for_needs_the_full_suite(
        self, project: Project
    ):
        project.put_file("src/protean/new.py")

        assert project.reason() == (
            "no test in the maps reads 50 files next to the new file src/protean/new.py"
        )

    @pytest.mark.parametrize("path", ["docs/new.md", "new.md"])
    def test_another_new_file_no_test_scans_for_selects_nothing(
        self, project: Project, path: str
    ):
        project.put_file(path)

        assert project.select() == Selection({}, {path: NEW})

    def test_a_new_file_that_the_maps_hold_selects_the_tests_that_read_it(
        self, project: Project
    ):
        base = project.git("rev-parse", "HEAD")
        project.put_file("pages/new.txt")
        readers = {f"pages/{number:02}.txt": [FIFTY] for number in range(50)}
        project.write_reads(project.commit(), readers | {"pages/new.txt": [TOTAL]})

        assert project.select(base) == Selection(
            {
                TOTAL: "read pages/new.txt",
                FIFTY: "reads 50 or more files in pages/, as pages/new.txt is new",
            }
        )


class TestFilesNewerThanTheMaps:
    """The base holds the changed file, and the commit of the maps lacks it."""

    @staticmethod
    def _change(project: Project, path: str, change: str) -> str:
        project.put_file(path, "first\n")
        base = project.commit()
        project.change_file(path, change)
        return base

    @pytest.mark.parametrize("change", ["edit", "delete", "untrack"])
    def test_a_change_selects_the_tests_that_scan_the_folder(
        self, project: Project, change: str
    ):
        base = self._change(project, "pages/new.txt", change)

        assert project.select(base) == Selection(
            {
                f"{READS}::test_reads_fifty_pages": (
                    "reads 50 or more files in pages/, as pages/new.txt is newer than the maps"
                )
            }
        )

    @pytest.mark.parametrize("path", ["docs/new.md", "new.md"])
    def test_a_change_no_test_scans_for_selects_nothing(
        self, project: Project, path: str
    ):
        base = self._change(project, path, "edit")

        assert project.select(base) == Selection({}, {path: NEWER})


class TestFunctions:
    @pytest.mark.parametrize(
        ("old", "new", "tests"),
        [
            ("self.size / RATE", "self.size // RATE", {WEIGHT}),
            ("return self.size * RATE", "return RATE * self.size", {TOTAL}),
            ("def discount(price: int)", "def discount(price: float)", {DISCOUNT}),
        ],
        ids=["body", "property", "signature"],
    )
    def test_a_changed_function_selects_the_tests_that_ran_it(
        self, project: Project, old: str, new: str, tests: set[str]
    ):
        project.edit_file(SHOP, old, new)

        assert project.selected() == tests

    def test_a_property_setter_shares_the_name_of_its_getter(self, project: Project):
        project.edit_file(SHOP, "self.size = price // RATE", "self.size = price")

        assert project.selected() == {TOTAL}

    def test_the_function_is_looked_up_at_the_commit_of_the_maps(
        self, project: Project
    ):
        # A commit moves the function, and so does an edit after it.
        project.edit_file(SHOP, "RATE = 2", "RATE = 2\n\n\n\n\n\n\n\n")
        base = project.commit()
        project.edit_file(SHOP, "RATE = 2", "\n\n\nRATE = 2")
        project.edit_file(SHOP, "price - 1", "price - 2")

        assert project.selected(base) == {DISCOUNT}

    def test_a_removed_function_selects_the_tests_that_ran_it(self, project: Project):
        project.remove_lines(SHOP, "def discount(", 2)

        assert project.selected() == {DISCOUNT}

    def test_a_helper_under_tests_selects_the_tests_that_ran_it(self, project: Project):
        project.edit_file("tests/helpers.py", "return 1", "return 2")

        assert project.selected() == {f"{TESTS}::test_helper"}

    def test_a_function_no_test_ran_needs_the_full_suite(self, project: Project):
        project.edit_file(SHOP, "return 0", "return 1")

        assert project.reason() == f"no test in the maps ran never_run in {SHOP}"

    def test_a_new_function_selects_the_test_files_newer_than_the_maps(
        self, project: Project
    ):
        project.put_file(
            TESTS, (project.root / TESTS).read_text(encoding="utf-8") + "\n"
        )
        base = project.commit()
        project.edit_file(
            SHOP,
            "def never_run(",
            "def added() -> int:\n    return 9\n\n\ndef never_run(",
        )

        assert project.selected(base) == SHOP_TESTS

    def test_a_new_function_without_a_newer_test_file_needs_the_full_suite(
        self, project: Project
    ):
        project.edit_file(
            SHOP,
            "def never_run(",
            "def added() -> int:\n    return 9\n\n\ndef never_run(",
        )

        assert project.reason() == (
            f"the maps' commit has no added in {SHOP}, and no test file changed since"
        )


class TestCodeOutsideFunctions:
    @pytest.mark.parametrize(
        ("old", "new", "reason"),
        [
            ("RATE = 2", "RATE = 3", f"module-level code changed in {SHOP}"),
            (
                "size: int = 3",
                "size: int = 4",
                f"class Basket changed outside its methods in {SHOP}",
            ),
            (
                "class Basket:",
                "class Basket(object):",
                f"class Basket changed outside its methods in {SHOP}",
            ),
            ("    @property\n", "", f"a decorator of Basket.total changed in {SHOP}"),
        ],
        ids=["constant", "field", "bases", "decorator"],
    )
    def test_code_that_runs_at_import_needs_the_full_suite(
        self, project: Project, old: str, new: str, reason: str
    ):
        project.edit_file(SHOP, old, new)

        assert project.reason() == reason

    def test_an_import_selects_one_test_that_loads_the_file(self, project: Project):
        project.edit_file(SHOP, "import math", "import math, os")

        assert project.select() == Selection(
            {WEIGHT: f"loads {SHOP}, where an import changed"}
        )

    def test_an_import_in_a_file_no_test_ran_needs_the_full_suite(
        self, project: Project
    ):
        project.edit_file(
            "src/protean/child.py", "import Path", "import Path, PurePath"
        )

        assert "which no test in the maps ran" in project.reason()

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("The prices of a shop.", "What a shop charges."),
            ("The items a customer buys.", "The items\n\n    a customer buys."),
            ("Return the price of the basket.", "Return the price."),
            ("# The rate applies to each item.", "# One rate for all."),
            ("RATE = 2", "RATE = 2  # per item"),
            ("RATE = 2", "\n\nRATE = 2"),
        ],
    )
    def test_a_docstring_a_comment_or_a_blank_line_selects_nothing(
        self, project: Project, old: str, new: str
    ):
        project.edit_file(SHOP, old, new)

        assert project.selected() == set()

    @pytest.mark.parametrize(
        ("path", "old", "new"),
        [
            ("scripts/tool.py", "return 1", "return 2"),
            ("scripts/tool.py", "def tool", "def renamed"),
        ],
    )
    def test_code_outside_the_measured_folders_needs_the_full_suite(
        self, project: Project, path: str, old: str, new: str
    ):
        project.edit_file(path, old, new)

        assert project.reason() == f"the coverage map does not measure {path}"

    def test_a_comment_outside_the_measured_folders_selects_nothing(
        self, project: Project
    ):
        project.edit_file("scripts/tool.py", "return 1", "return 1  # one")

        assert project.selected() == set()

    def test_a_file_that_does_not_parse_needs_the_full_suite(self, project: Project):
        project.edit_file(SHOP, "RATE = 2", "RATE = ")

        assert project.reason() == f"{SHOP} does not parse"

    def test_a_deleted_module_needs_the_full_suite(self, project: Project):
        (project.root / SHOP).unlink()

        assert project.reason() == f"{SHOP} was deleted"


class TestOtherFiles:
    def test_a_changed_file_selects_the_tests_that_read_it(self, project: Project):
        project.put_file("docs/page.md", "# Changed\n")

        assert project.select() == Selection(
            {f"{READS}::test_reads_a_page": "read docs/page.md"}
        )

    def test_a_deleted_file_selects_the_tests_that_read_it(self, project: Project):
        (project.root / "docs" / "page.md").unlink()

        assert project.selected() == {f"{READS}::test_reads_a_page"}

    def test_a_file_git_stopped_tracking_counts_as_changed(self, project: Project):
        project.git("rm", "-q", "--cached", "docs/page.md")

        assert project.selected() == {f"{READS}::test_reads_a_page"}

    def test_every_test_that_read_the_file_is_selected(self, project: Project):
        project.put_file("pages/00.txt", "changed\n")

        assert project.selected() == {FIFTY, f"{READS}::test_reads_forty_nine_pages"}

    @pytest.mark.parametrize("change", ["edit", "delete", "untrack"])
    def test_a_file_no_test_read_selects_nothing(self, project: Project, change: str):
        project.change_file("docs/unread.md", change)

        assert project.select() == Selection({}, {"docs/unread.md": NOT_READ})

    def test_a_file_no_test_read_leaves_out_the_tests_that_scan_its_folder(
        self, project: Project
    ):
        project.put_file("pages/unread.txt")
        project.commit()
        project.write_maps()
        project.put_file("pages/unread.txt", "changed\n")

        assert project.select() == Selection({}, {"pages/unread.txt": NOT_READ})

    def test_a_file_that_replaced_a_folder_is_newer_than_the_maps(
        self, project: Project
    ):
        project.put_file("pages/sub/page.txt")
        project.commit()
        project.write_maps()
        shutil.rmtree(project.root / "pages" / "sub")
        project.put_file("pages/sub", "first\n")
        base = project.commit()
        project.put_file("pages/sub", "second\n")

        assert project.selected(base) == {FIFTY}

    def test_a_file_no_test_read_leaves_the_tests_of_another_change(
        self, project: Project
    ):
        project.put_file("docs/unread.md", "# Changed\n")
        project.edit_file(SHOP, "price - 1", "price - 2")

        assert project.selected() == {DISCOUNT}

    def test_a_file_no_test_read_leaves_the_full_suite_of_another_change(
        self, project: Project
    ):
        project.put_file("docs/unread.md", "# Changed\n")
        project.edit_file(SHOP, "RATE = 2", "RATE = 3")

        assert project.reason() == f"module-level code changed in {SHOP}"


class TestMapChecks:
    def test_no_change_selects_nothing(self, project: Project):
        assert project.selected() == set()

    @pytest.mark.parametrize("name", [COVERAGE_MAP, READS_MAP])
    def test_a_missing_map_needs_the_full_suite(self, project: Project, name: str):
        (project.map_dir / name).unlink()

        assert project.reason() == (f"{project.map_dir / name} does not exist")

    @pytest.mark.parametrize("name", [COVERAGE_MAP, READS_MAP])
    def test_an_unreadable_map_needs_the_full_suite(self, project: Project, name: str):
        (project.map_dir / name).write_text("no map", encoding="utf-8")

        assert project.reason() == (f"{project.map_dir / name} is unreadable")

    def test_a_damaged_map_needs_the_full_suite(self, project: Project):
        path = project.map_dir / COVERAGE_MAP
        document = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(document | {"tests": []}), encoding="utf-8")

        assert project.reason() == f"the maps in {project.map_dir} are unreadable"

    def test_an_empty_file_read_map_needs_the_full_suite(self, project: Project):
        project.write_reads(project.git("rev-parse", "HEAD"), {})
        project.put_file("docs/page.md", "# Changed\n")

        assert project.reason() == "the file-read map is empty"

    def test_a_map_that_names_no_commit_needs_the_full_suite(self, project: Project):
        path = project.map_dir / COVERAGE_MAP
        document = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(document | {"revision": None}), encoding="utf-8")

        assert project.reason() == f"the maps in {project.map_dir} name no commit"

    @pytest.mark.parametrize(
        ("name", "damage"),
        [
            (COVERAGE_MAP, {"files": []}),
            (COVERAGE_MAP, {"files": {SHOP: {}}}),
            (COVERAGE_MAP, {"files": {SHOP: {"functions": ["f"], "ran": 3}}}),
            (COVERAGE_MAP, {"files": {SHOP: {"functions": ["f"], "ran": [[[0]]]}}}),
            (
                COVERAGE_MAP,
                {"files": {SHOP: {"functions": ["f"], "ran": [[[-1], [0]]]}}},
            ),
            (
                COVERAGE_MAP,
                {"files": {SHOP: {"functions": ["f"], "ran": [[[0], [-1]]]}}},
            ),
            (COVERAGE_MAP, {"tests": "tests/test_shop.py::test_discount"}),
            (READS_MAP, {"readers": {"docs/page.md": None}}),
            (READS_MAP, {"readers": {"docs/page.md": f"{READS}::test_reads_a_page"}}),
            (READS_MAP, {"readers": {"docs/page.md": [1]}}),
            (READS_MAP, {"readers": {"docs/page.md": [""]}}),
            (READS_MAP, {"readers": {"docs/page.md": [["::"]]}}),
        ],
    )
    def test_a_map_of_another_shape_needs_the_full_suite(
        self, project: Project, name: str, damage: dict[str, Any]
    ):
        path = project.map_dir / name
        document = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(document | damage), encoding="utf-8")

        assert project.reason() == f"the maps in {project.map_dir} are unreadable"

    def test_a_file_with_a_byte_order_mark_is_read(self, project: Project):
        path = project.root / SHOP
        path.write_bytes(codecs.BOM_UTF8 + path.read_bytes())
        project.commit()
        project.write_maps()
        project.edit_file(SHOP, "price - 1", "price - 2")

        assert project.selected() == {DISCOUNT}

    def test_a_file_that_is_not_utf_8_needs_the_full_suite(self, project: Project):
        path = project.root / SHOP
        path.write_bytes(path.read_bytes() + b"# \xe9\n")

        assert project.reason() == f"{SHOP} does not parse"

    def test_a_renamed_file_counts_as_added_and_deleted(self, project: Project):
        project.git("mv", "docs/page.md", "docs/moved.md")

        assert project.select() == Selection(
            {f"{READS}::test_reads_a_page": "read docs/page.md"},
            {"docs/moved.md": NEW},
        )

    def test_a_folder_is_no_part_of_a_longer_name(self, project: Project):
        revision = project.git("rev-parse", "HEAD")
        readers = {f"docs_src/{number}.txt": [TOTAL] for number in range(50)}
        write_reads_map(project.map_dir, revision, readers)
        project.put_file("docs/new.md")

        assert project.select() == Selection({}, {"docs/new.md": NEW})

    def test_a_test_file_changed_back_to_the_mapped_version_is_selected(
        self, project: Project
    ):
        project.edit_file(TESTS, "discount(3) == 2", "discount(4) == 3")
        base = project.commit()
        project.edit_file(TESTS, "discount(4) == 3", "discount(3) == 2")

        assert project.selected(base) == SHOP_TESTS

    def test_a_new_class_selects_the_tests_newer_than_the_maps(self, project: Project):
        project.edit_file(TESTS, "discount(3) == 2", "discount(4) == 3")
        base = project.commit()
        added = "@id\nclass Added:\n    x = 1\n\n\ndef discount("
        project.edit_file(SHOP, "def discount(", added)

        assert project.selected(base) == SHOP_TESTS

    def test_a_file_newer_than_the_maps_needs_the_full_suite(self, project: Project):
        new = "src/protean/new.py"
        shutil.copyfile(project.root / SHOP, project.root / new)
        base = project.commit()
        project.edit_file(new, "price - 1", "price - 2")

        assert project.reason(base) == (
            "the maps' commit has no discount in src/protean/new.py, and no test file "
            "changed since"
        )

    def test_a_failing_git_command_needs_the_full_suite(self, project: Project):
        blob = project.git("rev-parse", f"HEAD:{SHOP}")
        (project.root / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        project.edit_file(SHOP, "price - 1", "price - 2")

        reason = project.reason()

        assert reason.startswith("git diff failed: ")
        assert "\n" not in reason

    def test_a_changed_file_that_cannot_be_read_needs_the_full_suite(
        self, project: Project
    ):
        (project.root / SHOP).unlink()
        (project.root / SHOP).symlink_to("missing.py")

        assert project.reason() == f"{SHOP} is unreadable"

    def test_maps_of_an_unknown_commit_need_the_full_suite(self, project: Project):
        write_coverage_map(project.map_dir, "0" * 40, [])
        write_reads_map(project.map_dir, "0" * 40, {})

        assert project.reason() == (
            "the maps were built at 000000000, a commit this clone does not have"
        )

    def test_maps_of_two_commits_need_the_full_suite(self, project: Project):
        write_reads_map(project.map_dir, project.commit(), {})

        assert "were built at different commits" in project.reason()

    def test_maps_of_another_branch_need_the_full_suite(self, project: Project):
        base = project.git("rev-parse", "HEAD")
        built_at = project.commit()
        project.write_maps()
        project.git("reset", "-q", "--hard", base)

        assert project.reason() == (
            f"the maps were built at {built_at[:9]}, which is not an ancestor of HEAD"
        )

    @pytest.mark.parametrize("base", ["no-such-branch", "--all"])
    def test_an_unknown_base_is_refused(self, project: Project, base: str):
        with pytest.raises(UnknownRevisionError, match=f"'{base}' is not a commit"):
            project.select(base)


class FakeGitHub:
    """The answers of the stand-in `gh`, and the calls it got."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.maps = folder / "maps"
        folder.mkdir()
        self.publish()

    def publish(self, *artifacts: dict[str, Any]) -> None:
        document = json.dumps({"artifacts": artifacts})
        (self.folder / "artifacts.json").write_text(document, encoding="utf-8")

    def fail(self, message: str) -> None:
        (self.folder / "error").write_text(message, encoding="utf-8")

    @property
    def calls(self) -> list[str]:
        log = self.folder / "calls"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    @property
    def downloads(self) -> list[str]:
        return [call.split()[2] for call in self.calls if call.startswith("run ")]


def _artifact(revision: str, **changes: Any) -> dict[str, Any]:
    run = {
        "id": 7,
        "head_sha": revision,
        "head_branch": "main",
        "repository_id": 1,
        "head_repository_id": 1,
    }
    artifact = {"expired": False, "created_at": "2026-01-02T06:00:00Z"}
    return {
        **artifact,
        **{key: value for key, value in changes.items() if key in artifact},
        "workflow_run": {
            **run,
            **{key: value for key, value in changes.items() if key in run},
        },
    }


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    path = os.pathsep.join([str(FAKE_GH), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("FAKE_GH", str(tmp_path / "github"))
    return FakeGitHub(tmp_path / "github")


class TestDownload:
    def _select(self, project: Project) -> Selection | FullSuite:
        return select_tests(project.root, "HEAD", None)

    def _use_only_git(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make `folder` the whole `PATH`, with git in it."""
        git = shutil.which("git")
        assert git is not None
        (folder / "git").symlink_to(git)
        monkeypatch.setenv("PATH", str(folder))

    def _publish_current(self, project: Project, github: FakeGitHub) -> str:
        revision = project.git("rev-parse", "HEAD")
        project.write_maps(github.maps)
        github.publish(_artifact(revision))
        return revision

    def test_missing_maps_are_downloaded_and_used(
        self, project: Project, github: FakeGitHub
    ):
        self._publish_current(project, github)
        shutil.rmtree(project.map_dir)
        project.edit_file(SHOP, "price - 1", "price - 2")

        assert self._select(project) == Selection({DISCOUNT: f"ran discount in {SHOP}"})
        assert github.downloads == ["7"]
        assert sorted(p.name for p in project.map_dir.iterdir()) == [
            COVERAGE_MAP,
            READS_MAP,
        ]

    def test_maps_built_on_the_current_branch_stay(
        self, project: Project, github: FakeGitHub
    ):
        base = project.git("rev-parse", "HEAD")
        project.put_file("docs/main.md")
        project.commit()
        self._publish_current(project, github)
        project.git("reset", "-q", "--hard", base)
        project.put_file("docs/branch.md")
        own = project.commit()
        project.write_maps()

        assert self._select(project) == Selection({})
        assert github.downloads == []
        assert TestMaps(project.map_dir).revision == own

    def test_an_artifact_of_an_unfetched_commit_is_downloaded_once(
        self, project: Project, github: FakeGitHub
    ):
        github.maps.mkdir()
        write_coverage_map(github.maps, "f" * 40, [])
        write_reads_map(github.maps, "f" * 40, {})
        github.publish(_artifact("f" * 40))

        for _ in range(2):
            assert self._select(project) == FullSuite(
                "the maps were built at fffffffff, a commit this clone does not have"
            )
        assert github.downloads == ["7"]

    def test_a_folder_that_cannot_hold_the_maps_needs_the_full_suite(
        self, project: Project, github: FakeGitHub
    ):
        self._publish_current(project, github)
        shutil.rmtree(project.map_dir)
        project.map_dir.write_text("a file", encoding="utf-8")

        assert self._select(project) == FullSuite(
            f"writing the test maps to {project.map_dir} failed"
        )

    def test_older_maps_are_replaced(self, project: Project, github: FakeGitHub):
        project.commit()
        newest = self._publish_current(project, github)

        assert self._select(project) == Selection({})
        assert github.downloads == ["7"]
        assert TestMaps(project.map_dir).revision == newest

    def test_unreadable_maps_are_replaced(self, project: Project, github: FakeGitHub):
        self._publish_current(project, github)
        (project.map_dir / READS_MAP).write_text("no map", encoding="utf-8")

        assert self._select(project) == Selection({})
        assert github.downloads == ["7"]

    def test_maps_as_new_as_the_artifact_stay(
        self, project: Project, github: FakeGitHub
    ):
        self._publish_current(project, github)

        assert self._select(project) == Selection({})
        assert github.downloads == []

    def test_maps_newer_than_the_artifact_stay(
        self, project: Project, github: FakeGitHub
    ):
        self._publish_current(project, github)
        project.commit()
        project.write_maps()

        assert self._select(project) == Selection({})
        assert github.downloads == []

    def test_the_newest_artifact_of_main_is_the_one_downloaded(
        self, project: Project, github: FakeGitHub
    ):
        revision = self._publish_current(project, github)
        shutil.rmtree(project.map_dir)
        later = "2026-01-03T06:00:00Z"
        github.publish(
            _artifact(revision, id=2),
            _artifact(revision, id=1, created_at="2026-01-01T06:00:00Z"),
            _artifact(revision, id=3, created_at=later, expired=True),
            _artifact(revision, id=4, created_at=later, head_branch="other"),
            _artifact(revision, id=5, created_at=later, head_repository_id=2),
        )

        self._select(project)

        assert github.downloads == ["2"]
        listing, download = github.calls
        assert listing == (
            "api repos/proteanhq/protean/actions/artifacts?name=test-map&per_page=100"
        )
        assert download.startswith(
            "run download 2 --repo proteanhq/protean --name test-map --dir "
        )

    def test_maps_of_another_branch_are_replaced(
        self, project: Project, github: FakeGitHub
    ):
        base = project.git("rev-parse", "HEAD")
        newest = project.commit()
        self._publish_current(project, github)
        project.git("checkout", "-q", "--detach", base)
        project.put_file("docs/other.md")
        project.commit()
        project.write_maps()
        project.git("checkout", "-q", "--detach", newest)

        assert self._select(project) == Selection({})
        assert github.downloads == ["7"]

    def test_a_downloaded_map_of_another_branch_needs_the_full_suite(
        self, project: Project, github: FakeGitHub
    ):
        base = project.git("rev-parse", "HEAD")
        project.commit()
        newest = self._publish_current(project, github)
        project.git("reset", "-q", "--hard", base)

        assert self._select(project) == FullSuite(
            f"the maps were built at {newest[:9]}, which is not an ancestor of HEAD"
        )

    def test_no_maps_and_no_artifact_need_the_full_suite(
        self, project: Project, github: FakeGitHub
    ):
        shutil.rmtree(project.map_dir)

        assert self._select(project) == FullSuite(
            f"{project.map_dir} holds no maps, and proteanhq/protean has no "
            "test-map artifact"
        )

    def test_local_maps_are_used_when_there_is_no_artifact(
        self, project: Project, github: FakeGitHub
    ):
        assert self._select(project) == Selection({})

    def test_a_failed_download_needs_the_full_suite(
        self, project: Project, github: FakeGitHub
    ):
        github.fail("HTTP 401\nTry gh auth login\n")

        assert self._select(project) == FullSuite(
            "downloading the test maps failed: HTTP 401 Try gh auth login"
        )

    def test_a_missing_gh_needs_the_full_suite(
        self, project: Project, monkeypatch: pytest.MonkeyPatch
    ):
        (project.root.parent / "bin").mkdir()
        self._use_only_git(project.root.parent / "bin", monkeypatch)

        assert self._select(project) == FullSuite(
            "downloading the test maps failed: gh is not installed"
        )

    def test_a_gh_that_does_not_start_needs_the_full_suite(
        self, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        (tmp_path / "broken").mkdir()
        gh = tmp_path / "broken" / "gh"
        gh.write_bytes(b"\x7fELF")
        gh.chmod(0o755)
        self._use_only_git(gh.parent, monkeypatch)

        assert self._select(project) == FullSuite(
            "downloading the test maps failed: gh does not start"
        )

    def test_a_long_error_of_gh_is_cut(self, project: Project, github: FakeGitHub):
        github.fail("word " * 1000)

        selection = self._select(project)

        assert isinstance(selection, FullSuite)
        assert selection.reason.endswith("word [...]")
        assert len(selection.reason) < 400

    def test_a_slow_gh_is_stopped(self, monkeypatch: pytest.MonkeyPatch):
        def time_out(*_: Any, timeout: int, **__: Any) -> None:
            raise subprocess.TimeoutExpired("gh", timeout)

        with monkeypatch.context() as patch:
            patch.setattr("protean.cli._map_download.subprocess.run", time_out)
            with pytest.raises(DownloadError, match="gh took over 300 seconds"):
                _gh("api")

    @pytest.mark.parametrize(
        "answer", ["no JSON", '{"artifacts": 3}', '{"artifacts": [{"expired": false}]}']
    )
    def test_an_unreadable_artifact_list_needs_the_full_suite(
        self, project: Project, github: FakeGitHub, answer: str
    ):
        (github.folder / "artifacts.json").write_text(answer, encoding="utf-8")

        assert self._select(project) == FullSuite(
            "the artifact list of GitHub is unreadable"
        )

    def test_an_incomplete_artifact_leaves_the_local_maps(
        self, project: Project, github: FakeGitHub
    ):
        local = TestMaps(project.map_dir).revision
        project.commit()
        self._publish_current(project, github)
        (github.maps / READS_MAP).unlink()

        selection = self._select(project)

        assert isinstance(selection, FullSuite)
        assert selection.reason.endswith("reads.json does not exist")
        assert TestMaps(project.map_dir).revision == local


class TestCommand:
    @pytest.fixture(autouse=True)
    def in_project(
        self, project: Project, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("protean.cli.test.REPO_ROOT", project.root)
        monkeypatch.chdir(project.root)

    def _run(self, *args: str):
        return CliRunner().invoke(app, ["test", "-n", "0", "--affected", *args])

    def test_list_prints_each_test_with_its_rule(self, project: Project):
        project.edit_file(SHOP, "price - 1", "price - 2")

        result = self._run("HEAD", "--list")

        assert result.exit_code == 0
        assert result.output == f"{DISCOUNT}\tran discount in {SHOP}\n"

    def test_list_prints_the_reason_and_every_test_for_the_full_suite(
        self, project: Project
    ):
        project.edit_file(SHOP, "RATE = 2", "RATE = 3")

        result = self._run("HEAD", "--list")

        assert result.exit_code == 0
        reason, *tests = result.output.splitlines()
        assert reason == f"Full core suite: module-level code changed in {SHOP}"
        assert set(tests) >= {f"{test}\tfull core suite" for test in SHOP_TESTS}
        assert {test.partition("::")[0] for test in tests} == {
            TESTS,
            READS,
            "tests/test_market.py",
            "tests/stages_test.py",
        }

    def test_list_prints_each_file_that_selects_no_test(self, project: Project):
        project.put_file("docs/new.md")
        project.put_file("docs/unread.md", "# Changed\n")
        project.edit_file(SHOP, "price - 1", "price - 2")

        result = self._run("HEAD", "--list")

        assert result.exit_code == 0
        assert result.output == (
            f"No test for docs/new.md: {NEW}\n"
            "No test for docs/unread.md: no test in the maps read it\n"
            f"{DISCOUNT}\tran discount in {SHOP}\n"
        )

    def test_list_prints_the_files_of_an_empty_selection(self, project: Project):
        project.put_file("docs/unread.md", "# Changed\n")

        result = self._run("HEAD", "--list")

        assert result.exit_code == 0
        assert result.stdout == f"No test for docs/unread.md: {NOT_READ}\n"

    def test_a_map_dir_is_read_with_no_download(
        self, project: Project, github: FakeGitHub, tmp_path: Path
    ):
        project.map_dir.rename(tmp_path / "maps")
        project.edit_file(SHOP, "price - 1", "price - 2")

        result = self._run("HEAD", "--list", "--map-dir", str(tmp_path / "maps"))

        assert result.exit_code == 0
        assert result.output == f"{DISCOUNT}\tran discount in {SHOP}\n"
        assert github.calls == []

    def test_the_reason_comes_before_the_output_of_pytest(self, project: Project):
        shutil.rmtree(project.map_dir)
        cmd = [sys.executable, str(FAKE_GH.parent / "run_affected.py")]

        result = subprocess.run(
            [*cmd, str(project.root)], capture_output=True, text=True, check=False
        )

        assert result.stdout.startswith("Full core suite: ")
        assert " passed" in result.stdout

    @pytest.mark.parametrize(
        ("options", "workers"),
        [(["-n", "2"], ["-n", "2"]), (["--sequential"], [])],
    )
    @pytest.mark.parametrize(
        ("old", "new"), [("price - 1", "price - 2"), ("RATE = 2", "RATE = 3")]
    )
    def test_pytest_runs_at_the_repo_root_with_the_workers_asked_for(
        self,
        project: Project,
        monkeypatch: pytest.MonkeyPatch,
        options: list[str],
        workers: list[str],
        old: str,
        new: str,
    ):
        calls: list[tuple[list[str], Path]] = []
        monkeypatch.setattr(
            "protean.cli.test.subprocess.call",
            lambda cmd, cwd: calls.append((cmd, cwd)) or 0,
        )
        monkeypatch.chdir(project.root / "docs")
        project.edit_file(SHOP, old, new)

        CliRunner().invoke(app, ["test", *options, "--affected", "HEAD"])

        [(cmd, cwd)] = calls
        assert cwd == project.root
        start = cmd.index("-n") if "-n" in cmd else len(cmd)
        assert cmd[start : start + 2] == workers

    def test_another_checkout_is_refused(
        self, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        project.git("worktree", "add", "-q", "--detach", str(tmp_path / "second"))
        monkeypatch.chdir(tmp_path / "second")

        result = self._run("HEAD", "--list")

        assert result.exit_code == 2
        assert "protean is installed from" in " ".join(result.output.split())

    def test_a_failed_download_runs_the_full_suite(
        self, project: Project, github: FakeGitHub, capfd
    ):
        shutil.rmtree(project.map_dir)
        github.fail("no network\n")

        result = self._run("HEAD")

        assert result.output == (
            "Full core suite: downloading the test maps failed: no network\n"
        )
        assert "reads_test.py" in capfd.readouterr().out

    def test_the_selected_tests_run_on_several_workers(self, project: Project, capfd):
        project.edit_file(SHOP, "price - 1", "price - 1 + 0")

        result = CliRunner().invoke(app, ["test", "-n", "2", "--affected", "HEAD"])

        assert result.exit_code == 0
        assert "1 passed" in capfd.readouterr().out

    def test_only_the_selected_tests_run(self, project: Project, capfd):
        project.edit_file(SHOP, "price - 1", "price - 1 + 0")

        result = self._run("HEAD")

        assert result.exit_code == 0
        assert result.output == "Running 1 affected core tests…\n"
        assert "1 passed" in capfd.readouterr().out

    def test_a_failing_selected_test_fails_the_command(self, project: Project, capfd):
        project.edit_file(SHOP, "price - 1", "price - 2")

        result = self._run("HEAD")

        assert result.exit_code == 1
        assert result.output == "Running 1 affected core tests…\n"
        assert "1 failed" in capfd.readouterr().out

    def test_the_full_suite_runs_after_its_reason(self, project: Project, capfd):
        project.edit_file(SHOP, "RATE = 2", "RATE = 3")

        result = self._run("HEAD")

        assert result.exit_code == 1
        assert (
            result.output == f"Full core suite: module-level code changed in {SHOP}\n"
        )
        ran = capfd.readouterr().out
        assert "reads_test.py" in ran
        assert "FAILED tests/test_shop.py::test_total" in ran

    @pytest.mark.parametrize(
        ("path", "text"),
        [(SHOP, "# A comment\n"), ("docs/unread.md", "# Changed\n")],
    )
    def test_an_empty_selection_exits_0(
        self, project: Project, capfd, path: str, text: str
    ):
        with (project.root / path).open("a", encoding="utf-8") as file:
            file.write(text)

        result = self._run("HEAD")

        assert result.exit_code == 0
        assert result.output == "No core test is affected by the changes since HEAD.\n"
        assert capfd.readouterr().out == ""

    @staticmethod
    def _put_ignored_pytest_ini(project: Project, setting: str) -> None:
        # Git ignores the file, so the change does not select the full suite.
        with (project.root / ".git/info/exclude").open("a", encoding="utf-8") as file:
            file.write("pytest.ini\n")
        project.put_file("pytest.ini", f"[pytest]\n{setting}\n")

    @pytest.mark.parametrize("workers", ["0", "2"])
    def test_a_selection_pytest_does_not_collect_exits_5(
        self, project: Project, workers: str
    ):
        self._put_ignored_pytest_ini(project, "python_files = nothing_*.py")
        project.edit_file(SHOP, "price - 1", "price - 1 + 0")

        result = CliRunner().invoke(app, ["test", "-n", workers, "--affected", "HEAD"])

        assert result.exit_code == 5
        assert result.output == (
            "Running 1 affected core tests…\nNo selected test was collected.\n"
        )

    @pytest.mark.parametrize("workers", ["0", "2"])
    def test_a_selected_test_missing_from_its_file_exits_5(
        self, project: Project, monkeypatch: pytest.MonkeyPatch, workers: str
    ):
        with (project.root / TESTS).open("a", encoding="utf-8") as file:
            file.write(
                '\n\nif "WITHOUT_DISCOUNT" in __import__("os").environ:\n'
                "    del test_discount\n"
            )
        project.commit()
        project.write_maps()
        monkeypatch.setenv("WITHOUT_DISCOUNT", "1")
        project.edit_file(SHOP, "price - 1", "price - 1 + 0")

        result = CliRunner().invoke(app, ["test", "-n", workers, "--affected", "HEAD"])

        assert result.exit_code == 5
        assert result.output == (
            "Running 1 affected core tests…\nNo selected test was collected.\n"
        )

    def test_a_pytest_usage_error_keeps_its_exit_code(self, project: Project, capfd):
        self._put_ignored_pytest_ini(project, "addopts = --no-such-option")
        project.edit_file(SHOP, "price - 1", "price - 1 + 0")

        result = self._run("HEAD")

        assert result.exit_code == 4
        assert result.output == "Running 1 affected core tests…\n"
        assert "--no-such-option" in capfd.readouterr().err

    def test_a_test_file_that_does_not_import_fails_the_command(self, project: Project):
        project.edit_file(TESTS, "import shop", "import missing_module")

        result = self._run("HEAD")

        assert result.exit_code == 1
        assert "Collecting the tests failed" in result.output
        assert "missing_module" in result.output


class TestOptions:
    @pytest.mark.parametrize(
        ("args", "message", "option"),
        [
            (["-c", "FULL", "--affected", "HEAD"], "the CORE category", "--affected"),
            (["-c", "PR", "--affected", "HEAD"], "the CORE category", "--affected"),
            (
                ["--affected", "HEAD", "select-adapters", "README.md"],
                "the CORE category",
                "--affected",
            ),
            (["--list"], "--affected", "--list"),
            (["--map-dir", "maps"], "--affected", "--map-dir"),
            (["--affected", "no-such-branch"], "is not a commit", "--affected"),
        ],
    )
    def test_a_wrong_combination_is_refused(
        self,
        args: list[str],
        message: str,
        option: str,
        monkeypatch: pytest.MonkeyPatch,
    ):
        # Without the check, the command would start a real suite.
        def refuse(*_: Any, **__: Any) -> None:
            raise AssertionError("a suite started")

        monkeypatch.setattr("protean.cli.test.TestRunner.run_command", refuse)
        monkeypatch.setattr("protean.cli.test._run_pr_category", refuse)
        result = CliRunner().invoke(app, ["test", *args], standalone_mode=False)

        assert isinstance(result.exception, typer.BadParameter)
        assert message in str(result.exception)
        assert result.exception.param_hint == option
