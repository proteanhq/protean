"""Pytest plugin that limits a run to the tests `protean test --affected` selects."""

from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from protean.cli._test_maps import file_of

_selection = pytest.StashKey[set[str]]()
_paths = pytest.StashKey[set[str]]()


def function_id(nodeid: str) -> str:
    """Return a node ID without its parametrize suffix."""
    return nodeid.partition("[")[0]


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("protean affected tests")
    group.addoption(
        "--affected-tests",
        type=Path,
        help="Run only the test files and test functions this file lists, one per line",
    )
    group.addoption(
        "--affected-collected",
        type=Path,
        help="Write the ID of each collected test function to this file, one per line",
    )


def pytest_configure(config: pytest.Config) -> None:
    listed: Path | None = config.getoption("--affected-tests")
    if listed is None:
        return
    selection = set(listed.read_text(encoding="utf-8").splitlines())
    paths = {file_of(entry) for entry in selection}
    for path in list(paths):
        paths.update(str(parent) for parent in PurePosixPath(path).parents)
    config.stash[_selection] = selection
    config.stash[_paths] = paths


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    paths = config.stash.get(_paths, None)
    if paths is None or not collection_path.is_relative_to(config.rootpath):
        return None
    relative = collection_path.relative_to(config.rootpath).as_posix()
    # None leaves the decision to the other rules, such as a `collect_ignore`.
    return None if relative in paths else True


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    selection = config.stash.get(_selection, None)
    if selection is None:
        return
    kept: list[pytest.Item] = []
    left_out: list[pytest.Item] = []
    for item in items:
        test = function_id(item.nodeid)
        selected = test in selection or file_of(test) in selection
        (kept if selected else left_out).append(item)
    if left_out:
        config.hook.pytest_deselected(items=left_out)
        items[:] = kept


def pytest_collection_finish(session: Any) -> None:
    out: Path | None = session.config.getoption("--affected-collected")
    if out is not None:
        tests = dict.fromkeys(function_id(item.nodeid) for item in session.items)
        out.write_text("".join(f"{test}\n" for test in tests), encoding="utf-8")
