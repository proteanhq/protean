#!/usr/bin/env python3
"""Build the maps that `protean test --affected` reads.

    make test-map        # or: uv run python scripts/test_map.py

The core suite runs once under coverage.py with the plugin in
`scripts/test_map_hooks/`. Two files in `.test-map/` hold the result, and each
records the commit it was built at:

- `coverage.json`, the coverage map: the functions each test function ran in
  `src/protean`, `tests/` and `docs_src/`.
- `reads.json`, the file-read map: the test functions that opened each tracked
  non-Python file and each tracked file under `tests/`.

The script needs a clean working tree, because the maps describe a commit. It
exits non-zero, and leaves no maps, when a test fails. A failed test may not reach
all the code it covers, so a map would miss it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from coverage import CoverageData
from test_audit import CORE_ARGS, _toml_table
from test_map_hooks.protean_map_recorder import (
    CONTEXT_VAR,
    FIXTURE_PREFIX,
    LOG_VAR,
    REPO_VAR,
)

from protean.cli._source_changes import SourceFile
from protean.cli._test_maps import (
    COVERAGE_MAP,
    MEASURED_FOLDERS,
    OUTSIDE_FUNCTIONS,
    READS_MAP,
    write_coverage_map,
    write_reads_map,
)

HOOKS = Path(__file__).resolve().parent / "test_map_hooks"
REPO = Path(__file__).resolve().parents[1]


class BuildError(RuntimeError):
    """The maps could not be built."""


def coverage_config(repo: Path, data_file: Path) -> str:
    """Return the coverage config of the map run, as TOML.

    Every process of the run reads this config through `COVERAGE_PROCESS_START`,
    so a child process starts in the context its environment names.
    """
    return _toml_table(
        "tool.coverage.run",
        {
            "source": [str(repo / folder) for folder in MEASURED_FOLDERS],
            "data_file": str(data_file),
            "parallel": True,
            # The `sysmon` core does not record contexts set with `switch_context`.
            "core": "ctrace",
            # Save the data of a child process that ends through `os._exit` too.
            "patch": ["_exit"],
            "context": f"${{{CONTEXT_VAR}-}}",
        },
    )


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise BuildError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def _run_environment(repo: Path, config: Path, log: Path) -> dict[str, str]:
    # A map run inside another measured run must not report to that run.
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("COVERAGE_", "PYTEST_")) and name != CONTEXT_VAR
    }
    path = [str(HOOKS), *filter(None, [env.get("PYTHONPATH")])]
    return env | {
        "PYTHONPATH": os.pathsep.join(path),
        "COVERAGE_PROCESS_START": str(config),
        REPO_VAR: str(repo),
        LOG_VAR: str(log),
    }


def run_suite(repo: Path, work: Path, workers: str) -> None:
    """Run the core suite of `repo` and leave its raw records in `work`."""
    config = work / "coveragerc.toml"
    config.write_text(coverage_config(repo, work / ".coverage"), encoding="utf-8")
    env = _run_environment(repo, config, work / "records.jsonl")
    pytest = [sys.executable, "-m", "pytest", "-p", "protean_map_plugin", *CORE_ARGS]
    code = subprocess.run(
        [*pytest, "-n", workers, "--dist", "loadfile"], cwd=repo, env=env, check=False
    ).returncode
    if code != 0:
        raise BuildError(f"the core suite exited {code}")
    combine = [sys.executable, "-m", "coverage", "combine", "--quiet"]
    if subprocess.run(
        [*combine, "--rcfile", str(config)], cwd=repo, check=False
    ).returncode:
        raise BuildError("combining the coverage data failed")


def read_records(log: Path) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Return the files each context read and the shared fixtures it used."""
    reads: dict[str, set[str]] = defaultdict(set)
    uses: dict[str, set[str]] = defaultdict(set)
    by_kind = {"read": reads, "uses": uses}
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            kind, context, value = json.loads(line)
            by_kind[kind][context].add(value)
    return reads, uses


def tests_by_fixture(uses: Mapping[str, Iterable[str]]) -> dict[str, set[str]]:
    """Return the tests that used each shared fixture, directly or through another."""
    tests: dict[str, set[str]] = defaultdict(set)
    for context in uses:
        if context.startswith(FIXTURE_PREFIX) or not context:
            continue
        pending, seen = [*uses[context]], set()
        while pending:
            fixture = pending.pop()
            if fixture not in seen:
                seen.add(fixture)
                tests[fixture].add(context)
                pending.extend(uses.get(fixture, ()))
    return tests


def _tests_of(context: str, by_fixture: Mapping[str, set[str]]) -> Iterable[str]:
    if context.startswith(FIXTURE_PREFIX):
        return by_fixture.get(context, ())
    return [context] if context else []


def functions_by_test(
    data: CoverageData,
    repo: Path,
    by_fixture: Mapping[str, set[str]],
    tracked: set[str],
) -> Iterator[tuple[str, dict[str, set[str]]]]:
    """Yield each tracked Python file, with the functions each test ran in it."""
    for filename in sorted(data.measured_files()):
        path = Path(filename).relative_to(repo).as_posix()
        # Jinja runs a template under the template's own file name. The file-read
        # map holds the templates.
        if path not in tracked or not path.endswith(".py"):
            continue
        source = SourceFile(Path(filename).read_text(encoding="utf-8-sig"))
        function_at = {
            line: name
            for name, bodies in source.function_bodies.items()
            for first, last in bodies
            for line in range(first, last + 1)
        }
        by_context: dict[str, set[str]] = defaultdict(set)
        for line, contexts in data.contexts_by_lineno(filename).items():
            for context in contexts:
                by_context[context].add(function_at.get(line, OUTSIDE_FUNCTIONS))
        by_test: dict[str, set[str]] = defaultdict(set)
        for context, functions in by_context.items():
            for test in _tests_of(context, by_fixture):
                by_test[test] |= functions
        yield path, by_test


def readers_by_file(
    reads: Mapping[str, Iterable[str]],
    by_fixture: Mapping[str, set[str]],
    tracked: set[str],
) -> dict[str, set[str]]:
    """Return the tests that opened each tracked file."""
    readers: dict[str, set[str]] = defaultdict(set)
    for context, files in reads.items():
        tests = _tests_of(context, by_fixture)
        for file in tracked.intersection(files):
            readers[file].update(tests)
    return {file: tests for file, tests in readers.items() if tests}


def _clean_revision(repo: Path) -> str:
    """Return the commit of `HEAD`, which the working tree has to match."""
    if _git(repo, "status", "--porcelain"):
        raise BuildError("the working tree has changes, commit them first")
    return _git(repo, "rev-parse", "HEAD").strip()


def build(repo: Path, workers: str) -> Path:
    """Run the core suite of `repo` once and return the folder that holds the maps.

    Raises:
        BuildError: The working tree has changes, a test failed, or git or coverage.py
            failed.
    """
    repo = repo.resolve()
    map_dir = repo / ".test-map"
    revision = _clean_revision(repo)
    tracked = set(_git(repo, "ls-files", "-z").split("\0"))

    # The old maps go first, so a failed run leaves none.
    for name in (COVERAGE_MAP, READS_MAP):
        (map_dir / name).unlink(missing_ok=True)
    work = map_dir / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    try:
        run_suite(repo, work, workers)
        reads, uses = read_records(work / "records.jsonl")
        by_fixture = tests_by_fixture(uses)
        data = CoverageData(basename=str(work / ".coverage"))
        data.read()
        functions = list(functions_by_test(data, repo, by_fixture, tracked))
        # The line numbers of the data fit only the files the suite ran.
        if _clean_revision(repo) != revision:
            raise BuildError("HEAD moved while the suite ran")
        write_coverage_map(map_dir, revision, functions)
        write_reads_map(map_dir, revision, readers_by_file(reads, by_fixture, tracked))
    finally:
        shutil.rmtree(work)
    return map_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo", type=Path, default=REPO, help="root of the checkout")
    parser.add_argument(
        "-n", "--workers", default="logical", help="number of pytest-xdist workers"
    )
    args = parser.parse_args()
    try:
        map_dir = build(args.repo, args.workers)
    except BuildError as exc:
        print(f"test map: {exc}", file=sys.stderr)
        return 1
    print(f"test map: wrote {map_dir / COVERAGE_MAP} and {map_dir / READS_MAP}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
