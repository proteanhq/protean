"""Select the core tests that the changes since a commit can affect."""

import os
import subprocess
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import assert_never

from protean.cli._map_download import contains, has_commit, newest_maps
from protean.cli._source_changes import (
    Owner,
    OwnerKind,
    SourceFile,
    changed_owners,
)
from protean.cli._test_maps import MEASURED_FOLDERS, MapError, TestMaps, file_of

MAP_DIR = ".test-map"
PLUGIN = "protean.cli._affected_plugin"

# A change to one of these files can change the result of any test.
SHARED_FILES = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "tests/adapters.toml",
        "tests/shared.py",
        # Pytest reads each of these in place of its settings in pyproject.toml.
        "pytest.toml",
        ".pytest.toml",
        "pytest.ini",
        ".pytest.ini",
    }
)
SUPPORT_FOLDER = "tests/support/"
# A test that reads this many files of a top folder scans the folder, so a new
# file there can change its result.
FOLDER_SCAN = 50

IN_CHANGED_TEST_FILE = "in a changed test file"
IN_TEST_FILE_NEWER_THAN_MAPS = "in a test file changed since the maps were built"

# The exit code pytest returns when it collects no tests.
NO_TESTS_EXIT_CODE = 5


class UnknownRevisionError(ValueError):
    """The base is no commit of this repo."""


class CollectionError(RuntimeError):
    """Pytest could not collect the tests. The message is its output."""


@dataclass(frozen=True)
class Selection:
    """The selected test functions, each with the rule that selected it.

    `files_without_tests` holds each changed non-Python file that selects no test,
    with the reason.
    """

    tests: Mapping[str, str]
    files_without_tests: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FullSuite:
    """The changes need the full core suite."""

    reason: str


class _NeedsFullSuite(Exception):
    """Raised while selecting, with the reason as its message."""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=False
    )


def _git_output(repo: Path, *args: str) -> bytes:
    result = _git(repo, *args)
    if result.returncode != 0:
        error = result.stderr.decode(errors="replace")
        raise _NeedsFullSuite(f"git {args[0]} failed: {error}")
    return result.stdout


def _git_paths(repo: Path, *args: str) -> list[str]:
    return [os.fsdecode(part) for part in _git_output(repo, *args).split(b"\0") if part]


def changed_files(repo: Path, revision: str) -> dict[str, str]:
    """Map each path that differs between a commit and the working tree to its status.

    The status is git's: `A` for an added file, `D` for a deleted one, and another
    letter for a changed one. An untracked file counts as added, unless the commit
    holds it.
    """
    parts = _git_paths(repo, "diff", "--name-status", "--no-renames", "-z", revision)
    changes = dict(zip(parts[1::2], parts[::2], strict=True))
    untracked = _git_paths(repo, "ls-files", "--others", "--exclude-standard", "-z")
    # A file that git no longer tracks but that still exists shows up as deleted
    # in the diff and as untracked here.
    for path in untracked:
        changes[path] = "M" if path in changes else "A"
    return changes


def collect_tests(repo: Path, files: Iterable[str] | None = None) -> list[str]:
    """Return the ID of each core test function, or of those in `files` only.

    Raises:
        CollectionError: Pytest could not collect the tests.
    """
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "collected"
        cmd = ["pytest", "--co", "-qq", "-p", "no:cacheprovider", "-p", PLUGIN]
        cmd += [f"--ignore={SUPPORT_FOLDER}", f"--affected-collected={out}"]
        if files is not None:
            cmd.append(write_selection(Path(folder), files))
        result = subprocess.run(
            cmd,
            cwd=repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        if result.returncode not in (0, NO_TESTS_EXIT_CODE) or not out.exists():
            raise CollectionError(result.stdout.strip())
        return out.read_text(encoding="utf-8").splitlines()


def write_selection(folder: Path, entries: Iterable[str]) -> str:
    """Write test files and test functions to a file, and return the plugin's option."""
    path = folder / "selection"
    path.write_text("".join(f"{entry}\n" for entry in entries), encoding="utf-8")
    return f"--affected-tests={path}"


def _is_shared(path: str) -> bool:
    if path in SHARED_FILES or PurePosixPath(path).name == "conftest.py":
        return True
    return path.startswith(SUPPORT_FOLDER) and path.endswith(".py")


def _is_test_file(path: str) -> bool:
    """Whether pytest collects the file, by `python_files` in pyproject.toml."""
    name = PurePosixPath(path).name
    return path.startswith("tests/") and (
        any(fnmatchcase(name, x) for x in ("test_*.py", "*_test.py", "tests.py"))
    )


def _holds_doctests(repo: Path, path: str) -> bool:
    """Whether pytest looks for doctests in a file that is no test file."""
    if not path.startswith("tests/") or not path.endswith((".py", ".rst")):
        return False
    return b">>> " in (repo / path).read_bytes()


def select_tests(repo: Path, base: str, map_dir: Path | None) -> Selection | FullSuite:
    """Select the core tests that the changes since `base` can affect.

    Args:
        repo: The repo root.
        base: The commit to compare the working tree with.
        map_dir: The folder that holds the maps. None stands for `.test-map/` in the
            repo, after a download when `main` has newer maps.

    Raises:
        UnknownRevisionError: `base` is no commit.
        CollectionError: Pytest could not collect the changed test files.
    """
    resolved = _git(
        repo,
        "rev-parse",
        "--verify",
        "--quiet",
        "--end-of-options",
        f"{base}^{{commit}}",
    )
    if resolved.returncode != 0:
        raise UnknownRevisionError(f"'{base}' is not a commit of {repo}")
    revision = resolved.stdout.decode().strip()
    try:
        if map_dir is None:
            maps = newest_maps(repo, repo / MAP_DIR)
        else:
            maps = TestMaps(map_dir)
        _check_history(repo, maps.revision)
        return _Selector(repo, revision, maps).select()
    except (MapError, _NeedsFullSuite) as exc:
        # The command prints the reason on one line.
        return FullSuite(" ".join(str(exc).split()))


def _check_history(repo: Path, revision: str) -> None:
    """Refuse maps that describe a commit outside the history of `HEAD`."""
    built_at = f"the maps were built at {revision[:9]}"
    if not has_commit(repo, revision):
        raise _NeedsFullSuite(f"{built_at}, a commit this clone does not have")
    if not contains(repo, "HEAD", revision):
        raise _NeedsFullSuite(f"{built_at}, which is not an ancestor of HEAD")


class _Selector:
    def __init__(self, repo: Path, base: str, maps: TestMaps) -> None:
        self.repo = repo
        self.base = base
        self.maps = maps
        # The files that differ from the commit the maps were built at.
        self.since_maps = changed_files(repo, maps.revision)
        # The tests in every changed test file, by file.
        self.current: dict[str, list[str]] = {}
        self.selected: dict[str, str] = {}
        self.files_without_tests: dict[str, str] = {}

    def select(self) -> Selection:
        changes = changed_files(self.repo, self.base)
        for path in sorted(changes):
            if _is_shared(path):
                raise _NeedsFullSuite(f"{path} can affect every test")

        candidates = sorted(
            path
            for path in changes.keys() | self.since_maps.keys()
            if (self.repo / path).is_file()
            and (_is_test_file(path) or _holds_doctests(self.repo, path))
        )
        for test in collect_tests(self.repo, candidates) if candidates else []:
            self.current.setdefault(file_of(test), []).append(test)

        for path in sorted(changes):
            self._select_for(path, changes[path])
        for path in sorted(self.current.keys() & self.since_maps.keys()):
            self._add(self.current[path], IN_TEST_FILE_NEWER_THAN_MAPS)
        return Selection(self.selected, self.files_without_tests)

    def _add(self, tests: Iterable[str], rule: str) -> None:
        for test in sorted(tests):
            self.selected.setdefault(test, rule)

    def _select_for(self, path: str, status: str) -> None:
        if path in self.current:
            self._add(self.current[path], IN_CHANGED_TEST_FILE)
        if path in self.current and _is_test_file(path):
            if status == "A":
                self._add_folder_scans(path)
        elif not path.endswith(".py"):
            self._select_for_other_file(path, status)
        elif status == "A":
            if not self._add_folder_scans(path):
                raise _NeedsFullSuite(
                    f"no test in the maps reads {FOLDER_SCAN} files next to the new "
                    f"file {path}"
                )
        elif status == "D":
            raise _NeedsFullSuite(f"{path} was deleted")
        else:
            self._select_for_code(path)

    def _existing(self, tests: Iterable[str]) -> set[str]:
        """Leave out the tests that were removed since the maps were built."""
        return {
            test
            for test in tests
            if file_of(test) not in self.since_maps
            or test in self.current.get(file_of(test), ())
        }

    def _add_folder_scans(self, path: str, cause: str = "is new") -> bool:
        """Add the tests that read many files of the top folder of `path`.

        Returns whether there are any.
        """
        folder, slash, _ = path.partition("/")
        reads = Counter(
            test
            for file, tests in self.maps.readers.items()
            if slash and file.startswith(folder + slash)
            for test in tests
        )
        scans = self._existing(t for t, count in reads.items() if count >= FOLDER_SCAN)
        self._add(
            scans, f"reads {FOLDER_SCAN} or more files in {folder}/, as {path} {cause}"
        )
        return bool(scans)

    def _select_for_other_file(self, path: str, status: str) -> None:
        """Select for a non-Python file, or record why it selects no test."""
        if not self.maps.readers:
            raise _NeedsFullSuite("the file-read map is empty")
        mapped = self.maps.readers.get(path, ())
        readers = self._existing(mapped)
        self._add(readers, f"read {path}")
        scanned = False
        if status == "A" or not self._in_maps_commit(path, status):
            # The maps cannot name the readers of a file that their commit lacks.
            cause = "is new" if status == "A" else "is newer than the maps"
            scanned = self._add_folder_scans(path, cause)
            reason = (
                f"it {cause}, and no test in the maps reads {FOLDER_SCAN} files "
                "next to it"
            )
        elif mapped:
            reason = "the tests that read it were removed"
        else:
            reason = "no test in the maps read it"
        # `current` holds the doctests of a file that is no test file.
        if not (readers or scanned or path in self.current):
            self.files_without_tests[path] = reason

    def _in_maps_commit(self, path: str, status: str) -> bool:
        """Whether the maps' commit holds a file that changed since the base."""
        if path in self.since_maps:
            return self.since_maps[path] != "A"
        # The file is the same in the maps' commit and in the working tree.
        return status != "D"

    def _select_for_code(self, path: str) -> None:
        try:
            old = self._source_at(self.base, path)
            new = SourceFile((self.repo / path).read_text(encoding="utf-8-sig"))
            owners = changed_owners(old, new)
            if not owners:
                return
            same = self.base == self.maps.revision
            mapped = old if same else self._source_at(self.maps.revision, path)
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise _NeedsFullSuite(f"{path} does not parse") from exc
        except OSError as exc:
            raise _NeedsFullSuite(f"{path} is unreadable") from exc
        if not path.startswith(MEASURED_FOLDERS):
            raise _NeedsFullSuite(f"the coverage map does not measure {path}")
        for owner in owners:
            self._select_for_owner(path, owner, mapped)

    def _source_at(self, revision: str, path: str) -> SourceFile:
        """Return the file at a commit. A file the commit lacks counts as empty."""
        if not _git_paths(self.repo, "ls-tree", "-z", "--name-only", revision, path):
            return SourceFile("")
        text = _git_output(self.repo, "show", f"{revision}:{path}")
        return SourceFile(text.decode("utf-8-sig"))

    def _select_for_owner(self, path: str, owner: Owner, mapped: SourceFile) -> None:
        name = owner.name
        match owner.kind:
            case OwnerKind.IMPORT:
                loads = self._existing(self.maps.tests_that_ran(path))
                if not loads:
                    raise _NeedsFullSuite(
                        f"an import changed in {path}, which no test in the maps ran"
                    )
                self._add([min(loads)], f"loads {path}, where an import changed")
            case OwnerKind.MODULE:
                raise _NeedsFullSuite(f"module-level code changed in {path}")
            case _ if not mapped.defines(name):
                # `select` adds the tests of those files after every other rule.
                if not self.current.keys() & self.since_maps.keys():
                    raise _NeedsFullSuite(
                        f"the maps' commit has no {name} in {path}, and no test file "
                        "changed since"
                    )
            case OwnerKind.FUNCTION:
                self._select_for_function(path, name)
            case OwnerKind.DECORATOR:
                raise _NeedsFullSuite(f"a decorator of {name} changed in {path}")
            case OwnerKind.CLASS:
                raise _NeedsFullSuite(
                    f"class {name} changed outside its methods in {path}"
                )
            case _:  # pragma: no cover
                assert_never(owner.kind)

    def _select_for_function(self, path: str, name: str) -> None:
        tests = self._existing(self.maps.tests_that_ran(path, name))
        if not tests:
            raise _NeedsFullSuite(f"no test in the maps ran {name} in {path}")
        self._add(tests, f"ran {name} in {path}")
