"""The two maps that `make test-map` builds and `protean test --affected` reads.

The coverage map holds the functions each core test ran. The file-read map holds
the files each core test opened. `scripts/test_map.py` writes both.
"""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

COVERAGE_MAP = "coverage.json"
READS_MAP = "reads.json"
# The folders whose functions the coverage map records.
MEASURED_FOLDERS = ("src/protean/", "tests/", "docs_src/")
# Stands for the code of a file outside its function bodies.
OUTSIDE_FUNCTIONS = ""


class MapError(Exception):
    """The maps are missing, incomplete or unreadable."""


def function_id(nodeid: str) -> str:
    """Return a pytest node ID without its parametrize suffix."""
    return nodeid.partition("[")[0]


def file_of(test: str) -> str:
    """Return the file of a test function ID."""
    return test.partition("::")[0]


def write_coverage_map(
    map_dir: Path,
    revision: str,
    functions: Iterable[tuple[str, Mapping[str, Iterable[str]]]],
) -> None:
    """Write the coverage map.

    Args:
        map_dir: The folder the map goes to.
        revision: The commit the map was built at.
        functions: Each repo file, with the qualified names of the functions each
            test function ran in it.
    """
    test_ids: dict[str, int] = {}
    files: dict[str, dict[str, Any]] = {}
    for file, by_test in functions:
        name_ids: dict[str, int] = {}
        # Most tests run the same functions of a file as many other tests, so a
        # set of functions is stored once for all of them.
        tests_by_names: dict[tuple[int, ...], list[int]] = {}
        for test, names in by_test.items():
            ran = {name_ids.setdefault(name, len(name_ids)) for name in sorted(names)}
            test_id = test_ids.setdefault(test, len(test_ids))
            tests_by_names.setdefault(tuple(sorted(ran)), []).append(test_id)
        files[file] = {"functions": list(name_ids), "ran": [*tests_by_names.items()]}
    _write(
        map_dir / COVERAGE_MAP,
        {"revision": revision, "tests": list(test_ids), "files": files},
    )


def write_reads_map(
    map_dir: Path, revision: str, readers: Mapping[str, Iterable[str]]
) -> None:
    """Write the file-read map.

    Args:
        map_dir: The folder the map goes to.
        revision: The commit the map was built at.
        readers: Each repo file, with the test functions that opened it.
    """
    files = {path: sorted(tests) for path, tests in sorted(readers.items())}
    _write(map_dir / READS_MAP, {"revision": revision, "readers": files})


def _write(path: Path, document: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(document, separators=(",", ":")) + "\n", encoding="utf-8"
    )


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MapError(f"{path} does not exist") from exc
    except (OSError, ValueError) as exc:
        raise MapError(f"{path} is unreadable") from exc


class TestMaps:
    """Both maps, read from a folder.

    Args:
        map_dir: The folder that holds the maps.

    Raises:
        MapError: A map is missing or unreadable, or the two maps were built at
            different commits.
    """

    __test__ = False  # Prevent pytest from collecting this as a test class

    def __init__(self, map_dir: Path) -> None:
        coverage, reads = _read(map_dir / COVERAGE_MAP), _read(map_dir / READS_MAP)
        try:
            self.revision: str = coverage["revision"]
            test_ids = _test_ids(coverage["tests"])
            self.readers: dict[str, list[str]] = {
                file: _test_ids(tests) for file, tests in reads["readers"].items()
            }
            self._tests_by_function = {
                file: _tests_by_function(entry, test_ids)
                for file, entry in coverage["files"].items()
            }
            reads_revision = reads["revision"]
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            raise MapError(f"the maps in {map_dir} are unreadable") from exc
        if not isinstance(self.revision, str):
            raise MapError(f"the maps in {map_dir} name no commit")
        if reads_revision != self.revision:
            raise MapError(f"the maps in {map_dir} were built at different commits")

    def tests_that_ran(self, path: str, function: str | None = None) -> set[str]:
        """Return the tests that ran a function of `path`, or any code of it."""
        by_function = self._tests_by_function.get(path, {})
        if function is not None:
            return set(by_function.get(function, ()))
        return set().union(*by_function.values())


def _test_ids(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(
        isinstance(test, str) and "::" in test for test in value
    ):
        raise ValueError("the value is no list of test IDs")
    return value


def _tests_by_function(entry: Any, tests: list[str]) -> dict[str, set[str]]:
    by_function: dict[str, set[str]] = {name: set() for name in entry["functions"]}
    for functions, test_ids in entry["ran"]:
        # Python reads a negative index from the end of the list.
        if min([*functions, *test_ids], default=0) < 0:
            raise ValueError("an index is negative")
        names = [tests[test_id] for test_id in test_ids]
        for function in functions:
            by_function[entry["functions"][function]].update(names)
    return by_function
