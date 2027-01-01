"""The `protean test` commands and the runner for Protean's own test suite."""

import copy
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import webbrowser
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from dataclasses import dataclass, field
from enum import Enum, Flag
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from protean._deprecation import warn_from_registry
from protean.cli._affected import (
    NO_TESTS_EXIT_CODE,
    PLUGIN,
    CollectionError,
    FullSuite,
    UnknownRevisionError,
    collect_tests,
    select_tests,
    write_selection,
)
from protean.cli._helpers import visible_deprecations
from protean.cli.verify import _ANSI_RE, _SUMMARY_RE

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.infra.registry import AdapterRegistry

REPORT_PATH = Path("diff_coverage_report.html")
MAX_WORKERS = 3
COVERAGE_BASE_CMD = ["coverage", "run", "--parallel-mode", "-m"]
PYTEST_BASE_CMD = ["pytest", "--cache-clear", "--ignore=tests/support/"]
# CORE runs on pytest-xdist by default. ``loadfile`` keeps every test in a file
# on one worker, so a file's module-level caches (the mypy results in
# tests/ext/test_mypy_plugin.py) are computed once.
DEFAULT_CORE_WORKERS = "logical"

STYLE_BLOCK = """
<!-- Injected by protean CLI -->
<link href="https://fonts.googleapis.com/css2?family=Source+Sans+Pro:wght@300;400;600&display=swap" rel="stylesheet">
<style>
    body {{ font-family: "Source Sans Pro", sans-serif; margin: 20px; background-color: #f8f9fa; }}
    table {{ border-collapse: collapse; width: 100%; background: #fff; box-shadow: 0 2px 8px rgba(0,0,0,0.1); }}
    th, td {{ padding: 12px 15px; border: 1px solid #dee2e6; text-align: left; }}
    th {{ background-color: #343a40; color: white; }}
    tr:nth-child(even) {{ background-color: #f2f2f2; }}
    .low-coverage {{ color: red; font-weight: bold; }}
    .high-coverage {{ color: green; font-weight: bold; }}
</style>
"""

TEST_CONFIGS = {
    "databases": [
        "MEMORY",
        "POSTGRESQL",
        "POSTGRESQL_PSYCOPG2",
        "SQLITE",
        "MSSQL",
        "MYSQL",
        "MARIADB",
        "ELASTICSEARCH",
    ],
    "brokers": [
        "REDIS",
        "INLINE",
        "REDIS_PUBSUB",
    ],
    "eventstores": ["MEMORY", "MESSAGE_DB"],
    "full_matrix_flags": [
        "--slow",
        "--redis",
        "--sqlite",
        "--postgresql",
        "--message_db",
        "--elasticsearch",
        "--mssql",
        "--mysql",
    ],
}

# The conformance target of each ``TEST_CONFIGS["databases"]`` value, for the
# runs of ``-c DATABASE`` and ``-c FULL``.
DATABASE_ADAPTERS = {
    "MEMORY": "memory",
    "POSTGRESQL": "postgresql",
    # The PostgreSQL provider on its psycopg2 driver. psycopg 3 is the
    # default, and this target keeps the psycopg2 fallback under the suite.
    "POSTGRESQL_PSYCOPG2": "postgresql_psycopg2",
    "SQLITE": "sqlite",
    "MSSQL": "mssql",
    # The MySQL provider also serves the "mariadb" SQLAlchemy dialect. Every
    # dialect-sensitive branch in the adapter has to accept both names.
    "MYSQL": "mysql",
    "MARIADB": "mariadb",
    "ELASTICSEARCH": "elasticsearch",
}

# Tests outside tests/conformance/database/ that need a database service carry
# one of these markers. One run on this database covers them.
DATABASE_MARKER_EXPRESSION = "basic_storage or transactional"
DATABASE_MARKER_RUN = "POSTGRESQL"

# The adapter registry name of each ``TEST_CONFIGS["eventstores"]`` value, for
# the conformance run of ``-c EVENTSTORE``.
EVENT_STORE_ADAPTERS = {"MEMORY": "memory", "MESSAGE_DB": "message_db"}

# The adapter registry name of each ``TEST_CONFIGS["brokers"]`` value, for the
# conformance run of ``-c BROKER``.
BROKER_ADAPTERS = {"REDIS": "redis", "INLINE": "inline", "REDIS_PUBSUB": "redis_pubsub"}

# The two suites of FULL's first phase, split by the suite's own
# ``--service-tests`` option (tests/conftest.py). The in-memory suite needs no
# service, so it can spread over every CPU by file. The services suite keeps the
# tests of one server in one process, because they share its data.
FULL_MATRIX_IN_MEMORY = "Full Matrix: in-memory"
FULL_MATRIX_SERVICES = "Full Matrix: services"
FULL_MATRIX_SUITES = (FULL_MATRIX_IN_MEMORY, FULL_MATRIX_SERVICES)


class RunCategory(Enum):
    """Test run categories of ``protean test -c``."""

    CORE = "CORE"
    EVENTSTORE = "EVENTSTORE"
    DATABASE = "DATABASE"
    BROKER = "BROKER"
    COVERAGE = "COVERAGE"
    FULL = "FULL"
    PR = "PR"


# Database and event-store suites that point at the same server and database,
# keyed by the ``TEST_CONFIGS`` name. A conformance run looks up its entry's
# name in upper case when it has one, and its adapter's registry name
# otherwise. Suites that share a database cannot run at the
# same time: they create, drop or truncate the same tables.
SHARED_DATABASES = {
    "POSTGRESQL": "postgresql",
    "POSTGRESQL_PSYCOPG2": "postgresql",
    # The event-store suite and the event-store conformance suite both
    # truncate the whole Message DB store between tests.
    "MESSAGE_DB": "message_db",
}


@dataclass
class TestSuite:
    """A named test command, with the database it must hold alone."""

    __test__ = False  # Prevent pytest from collecting this as a test class
    name: str
    command: list[str]
    # Suites with the same ``shared_database`` run one at a time, even in
    # parallel mode. ``None`` means the suite needs no exclusive access.
    shared_database: str | None = None


@dataclass
class TestRunner:
    """Run test suites and keep the combined exit status.

    Args:
        measure_coverage: Whether the suites that normally run under ``coverage run``
            do so, and whether the run erases and combines coverage data.
    """

    __test__ = False  # Prevent pytest from collecting this as a test class

    def __init__(self, measure_coverage: bool = True) -> None:
        self.measure_coverage = measure_coverage
        self.exit_status = 0
        self._database_locks: dict[str, threading.Lock] = {}
        self._database_locks_guard = threading.Lock()

    def run_command(self, cmd: list[str], cwd: Path | None = None) -> int:
        """Run a command, in `cwd` when given, and return its exit code."""
        return subprocess.call(cmd, cwd=cwd)

    def track_exit_code(self, code: int) -> None:
        """Track the highest exit code encountered."""
        self.exit_status |= code

    def build_test_command(
        self,
        marker: str | None = None,
        config_flag: str | None = None,
        extra_flags: list[str] | None = None,
    ) -> list[str]:
        """Build a pytest command with optional marker and configuration."""
        cmd = PYTEST_BASE_CMD.copy()
        if marker:
            cmd.extend(["-m", marker])
        if config_flag:
            cmd.append(config_flag)
        if extra_flags:
            cmd.extend(extra_flags)
        return cmd

    def build_core_command(
        self, workers: str, dist: str = "loadfile", shard: str | None = None
    ) -> list[str]:
        """Build the CORE pytest command, spread over ``workers`` processes.

        ``dist`` is the pytest-xdist mode that assigns tests to the processes.
        ``"0"`` workers runs the suite in this one process. ``shard`` limits the
        run to one part of the test files, such as ``"1/2"``.
        """
        cmd = PYTEST_BASE_CMD.copy()
        if workers != "0":
            cmd.extend(["-n", workers, "--dist", dist])
        if shard is not None:
            cmd.append(f"--shard={shard}")
        return cmd

    def build_coverage_command(self, pytest_cmd: list[str]) -> list[str]:
        """Wrap a pytest command in ``coverage run``, unless coverage is off."""
        if not self.measure_coverage:
            return pytest_cmd
        return COVERAGE_BASE_CMD + pytest_cmd

    def erase_coverage(self) -> None:
        """Erase earlier coverage data, unless coverage is off."""
        if self.measure_coverage:
            self.track_exit_code(self.run_command(["coverage", "erase"]))

    def format_duration(self, seconds: float) -> str:
        """Format a duration in seconds as minutes and seconds."""
        minutes = int(seconds // 60)
        if minutes > 0:
            return f"{minutes}m {seconds % 60:.1f}s ({seconds:.2f} seconds)"
        return f"{seconds:.2f} seconds"

    def inject_html_style(self, path: Path) -> None:
        """Add the CSS style block to the HTML report at ``path``, once.

        A missing file is skipped.
        """
        with suppress(FileNotFoundError):
            html = path.read_text(encoding="utf-8")
            if "</head>" in html and STYLE_BLOCK not in html:
                html = html.replace("</head>", f"{STYLE_BLOCK}\n</head>")
                path.write_text(html, encoding="utf-8")

    def generate_test_suites(
        self, workers: str = DEFAULT_CORE_WORKERS, core: bool = True
    ) -> list[TestSuite]:
        """Build every suite of the full test run.

        ``workers`` spreads each part of the full matrix over that many
        processes. ``"0"`` runs each in one process. With ``core`` false, the
        tests that need no service are left out.
        """
        suites = []

        matrix_flags = TEST_CONFIGS["full_matrix_flags"]
        if core:
            in_memory_cmd = self.build_coverage_command(
                [
                    *self.build_core_command(workers),
                    "--service-tests=none",
                    *matrix_flags,
                    "tests",
                ]
            )
            suites.append(TestSuite(FULL_MATRIX_IN_MEMORY, in_memory_cmd))
        services_cmd = self.build_coverage_command(
            [
                # tests/conftest.py groups the tests that share a server.
                *self.build_core_command(workers, dist="loadgroup"),
                "--service-tests=only",
                *matrix_flags,
                "tests",
            ]
        )
        suites.append(TestSuite(FULL_MATRIX_SERVICES, services_cmd))

        suites.append(
            TestSuite(
                f"Database: {DATABASE_MARKER_RUN}",
                self.build_coverage_command(self.build_database_marker_command()),
                shared_database=SHARED_DATABASES.get(DATABASE_MARKER_RUN),
            )
        )
        for store in ["MESSAGE_DB"]:
            cmd = self.build_coverage_command(
                self.build_test_command("eventstore", f"--store={store}")
            )
            suites.append(
                TestSuite(
                    f"Event Store: {store}",
                    cmd,
                    shared_database=SHARED_DATABASES.get(store),
                )
            )

        # The manifest's conformance pairs run the database suite on every
        # database but memory, which the core part covers. It also lists the
        # marker run above.
        names = {suite.name for suite in suites}
        suites.extend(
            suite
            for suite in build_full_conformance_suites(self)
            if suite.name not in names
        )
        return suites

    def build_database_marker_command(self) -> list[str]:
        """Build the run of the tests outside the database suite that need a database.

        They carry ``basic_storage`` or ``transactional``, and run on
        ``DATABASE_MARKER_RUN``.
        """
        return self.build_test_command(
            marker=DATABASE_MARKER_EXPRESSION,
            extra_flags=[f"--db={DATABASE_MARKER_RUN}"],
        )

    def _database_lock(self, database: str) -> threading.Lock:
        """Return the lock that serializes suites sharing ``database``."""
        with self._database_locks_guard:
            return self._database_locks.setdefault(database, threading.Lock())

    def run_single_suite(self, suite: TestSuite, quiet: bool = False) -> int:
        """Run one suite under its shared-database lock and return its exit code."""
        print(f"🚀 Starting tests for {suite.name}...")

        cmd = suite.command
        if quiet:
            cmd = [*cmd, "--tb=short", "-q"]

        print(f"Running command: {' '.join(cmd)}")
        if suite.shared_database is None:
            result = self.run_command(cmd)
        else:
            with self._database_lock(suite.shared_database):
                result = self.run_command(cmd)
        status_icon = "✅" if result == 0 else "❌"
        print(
            f"{status_icon} {'Completed' if result == 0 else 'Failed'} tests for {suite.name}"
            + (f" (exit code: {result})" if result != 0 else "")
        )

        return result

    def run_test_suites_in_parallel(self, suites: list[TestSuite]) -> int:
        """Run the suites in parallel and return the combined exit status."""
        start_time = time.time()
        print(
            f"🔄 Running {len(suites)} test suites in parallel (max {MAX_WORKERS} workers)..."
        )

        self.erase_coverage()

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_suite = {
                executor.submit(self.run_single_suite, suite, quiet=True): suite
                for suite in suites
            }

            for i, future in enumerate(as_completed(future_to_suite), 1):
                suite = future_to_suite[future]
                try:
                    result = future.result()
                    self.track_exit_code(result)
                    print(f"📊 Progress: {i}/{len(suites)} test suites completed")
                except Exception as exc:  # noqa: BLE001 - one suite's crash must not stop the run
                    print(f"💥 Test suite '{suite.name}' generated an exception: {exc}")
                    self.track_exit_code(1)

        self._finalize_coverage_and_timing(start_time)
        return self.exit_status

    def run_test_suites_sequentially(self, suites: list[TestSuite]) -> int:
        """Run the suites one after another and return the combined exit status."""
        start_time = time.time()
        print("⏱️  Starting sequential test execution...")

        self.erase_coverage()

        for suite in suites:
            print(f"Running tests for {suite.name}…")

            result = self.run_command(suite.command)
            self.track_exit_code(result)

        self._finalize_coverage_and_timing(start_time)
        return self.exit_status

    def _finalize_coverage_and_timing(self, start_time: float) -> None:
        """Combine coverage when it is on and every suite passed, then print the run time."""
        if self.exit_status != 0:
            print(
                "\n❌ Some tests failed – skipping coverage combine."
                if self.measure_coverage
                else "\n❌ Some tests failed."
            )
        elif not self.measure_coverage:
            print("\n🎯 All tests passed. Coverage is off, so there is no report.")
        else:
            print(
                "\n🎯 All tests passed! Combining coverage data and generating report..."
            )
            for cmd in [
                ["coverage", "combine"],
                ["coverage", "xml"],
                ["coverage", "report"],
            ]:
                self.track_exit_code(self.run_command(cmd))

        duration = time.time() - start_time
        print(f"\n⏱️  Total execution time: {self.format_duration(duration)}")

    def run_category_tests(self, category: str) -> int:
        """Run the tests of one category and return the combined exit status."""
        if category == "EVENTSTORE":
            for store in TEST_CONFIGS["eventstores"]:
                print(f"Running tests for EVENTSTORE: {store}…")
                cmd = self.build_test_command("eventstore", f"--store={store}")
                self.track_exit_code(self.run_command(cmd))
            self._run_event_store_conformance()
        elif category == "DATABASE":
            self._run_database_conformance()
        elif category == "BROKER":
            self._run_broker_conformance()

        return self.exit_status

    def _run_database_conformance(self) -> None:
        """Run the database conformance suite on each database, memory included.

        Then run the marked database tests outside the suite on PostgreSQL.
        """
        for db in TEST_CONFIGS["databases"]:
            run = ConformanceRun("database", DATABASE_ADAPTERS[db])
            print(f"Running tests for DATABASE: {run.name}…")
            self.track_exit_code(self.run_command(conformance_run(self, run)))
        print(f"Running tests for DATABASE: {DATABASE_MARKER_RUN}…")
        self.track_exit_code(self.run_command(self.build_database_marker_command()))

    def _run_event_store_conformance(self) -> None:
        """Run the event-store conformance suite on each event store but memory.

        The core run already runs the suite on the memory store.
        """
        for store in TEST_CONFIGS["eventstores"]:
            if store == "MEMORY":
                continue
            run = ConformanceRun("event_store", EVENT_STORE_ADAPTERS[store])
            print(f"Running tests for EVENTSTORE: {run.name}…")
            self.track_exit_code(self.run_command(conformance_run(self, run)))

    def _run_broker_conformance(self) -> None:
        """Run the broker conformance suite on each broker but inline.

        The core run already runs the suite on the inline broker.
        """
        for broker in TEST_CONFIGS["brokers"]:
            if broker == "INLINE":
                continue
            run = ConformanceRun("broker", BROKER_ADAPTERS[broker])
            print(f"Running tests for BROKER: {run.name}…")
            self.track_exit_code(self.run_command(conformance_run(self, run)))

    def run_full_suite_with_matrix_first(self, suites: list[TestSuite]) -> int:
        """Run the full-matrix suites first, then the remaining suites in parallel."""
        start_time = time.time()
        print("🎯 Running full test suite with matrix-first approach...")

        self.erase_coverage()

        matrix_suites = [s for s in suites if s.name in FULL_MATRIX_SUITES]
        remaining_suites = [s for s in suites if s.name not in FULL_MATRIX_SUITES]

        if matrix_suites:
            self._run_matrix_suites(matrix_suites)

        if remaining_suites:
            self._run_remaining_suites(remaining_suites)

        self._finalize_coverage_and_timing(start_time)
        return self.exit_status

    def _run_matrix_suites(self, matrix_suites: list[TestSuite]) -> None:
        """Run the full-matrix suites one after another, recording each exit code."""
        print("🚀 Phase 1: Running full matrix test suite...")
        for suite in matrix_suites:
            result = self.run_single_suite(suite)
            self.track_exit_code(result)

            if result != 0:
                print(
                    f"⚠️  {suite.name} tests failed, but continuing with remaining suites..."
                )

    def _run_remaining_suites(self, remaining_suites: list[TestSuite]) -> None:
        """Run the remaining suites in parallel, recording each exit code."""
        print(
            f"\n🔄 Phase 2: Running {len(remaining_suites)} remaining test suites in parallel..."
        )

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_suite = {
                executor.submit(self.run_single_suite, suite, quiet=True): suite
                for suite in remaining_suites
            }

            for i, future in enumerate(as_completed(future_to_suite), 1):
                suite = future_to_suite[future]
                try:
                    result = future.result()
                    self.track_exit_code(result)
                    print(
                        f"📊 Progress: {i}/{len(remaining_suites)} remaining test suites completed"
                    )
                except Exception as exc:  # noqa: BLE001 - one suite's crash must not stop the run
                    print(f"💥 Test suite '{suite.name}' generated an exception: {exc}")
                    self.track_exit_code(1)

    def run_full_suite(
        self,
        sequential: bool = False,
        workers: str = DEFAULT_CORE_WORKERS,
        core: bool = True,
    ) -> int:
        """Run the complete test suite, or only its service tests without ``core``.

        By default the full-matrix suites run first, and the remaining suites
        then run in parallel. With ``sequential``, every suite runs one after
        another, each in one process, whatever ``workers`` says.
        """
        suites = self.generate_test_suites("0" if sequential else workers, core)

        if sequential:
            return self.run_test_suites_sequentially(suites)
        else:
            return self.run_full_suite_with_matrix_first(suites)

    def generate_diff_coverage_report(self) -> None:
        """Build, style and open the diff coverage report against main."""
        diff_cover_cmd = [
            "diff-cover",
            "coverage.xml",
            "--compare-branch=main",
            "--html-report",
            REPORT_PATH.name,
        ]

        if self.run_command(diff_cover_cmd) == 0:
            self.inject_html_style(REPORT_PATH)
            url = f"file://{os.path.abspath(REPORT_PATH.name)}"
            webbrowser.open(url)


# The repo root of a source checkout, found from this file.
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
ADAPTER_MANIFEST = REPO_ROOT / "tests" / "adapters.toml"
ADAPTER_LANES = ("core", "pr", "touched", "off")
ADAPTER_ENTRY_KEYS = frozenset(
    {
        "lane",
        "leg",
        "services",
        "paths",
        "markers",
        "databases",
        "stores",
        "conformance",
        "enables",
    }
)

# The entry-point group each port's adapters register under, as in
# ``protean.infra.registry``. The manifest check reads only the names in these
# groups, so it works without the adapters' optional dependencies.
CONFORMANCE_PORT_GROUPS = {
    "database": "protean.databases",
    "broker": "protean.brokers",
    "cache": "protean.caches",
    "event_store": "protean.event_stores",
}
CONFORMANCE_PORTS = tuple(CONFORMANCE_PORT_GROUPS)

# The adapter each conformance suite runs on with no ``--adapter``, as in
# tests/conformance/conftest.py. The core run covers it, so no manifest entry
# may list it.
CONFORMANCE_DEFAULT_ADAPTERS = {
    "database": "memory",
    "broker": "inline",
    "cache": "memory",
    "event_store": "memory",
}


@dataclass(frozen=True)
class ConformanceRun:
    """One run of ``tests/conformance/<port>/`` against one adapter.

    ``config`` is the JSON object the run passes as ``--adapter-config``, or
    ``None`` for the adapter's built-in configuration. ``label`` tells apart two
    runs of the same adapter, such as the SQL event store on SQLite and on
    PostgreSQL. A labelled run shares the database ``SHARED_DATABASES`` lists
    under its label.
    """

    __test__ = False  # Prevent pytest from collecting this as a test class

    port: str
    adapter: str
    config: str | None = None
    label: str | None = None

    @property
    def name(self) -> str:
        """The suite name, such as ``Conformance: event_store/sql (postgresql)``."""
        name = f"Conformance: {self.port}/{self.adapter}"
        return f"{name} ({self.label})" if self.label else name

    @property
    def shared_database(self) -> str | None:
        """The ``SHARED_DATABASES`` value of the run's label, or else of its adapter."""
        return SHARED_DATABASES.get((self.label or self.adapter).upper())


@dataclass
class AdapterEntry:
    """One adapter in tests/adapters.toml."""

    __test__ = False  # Prevent pytest from collecting this as a test class

    name: str
    lane: str
    leg: str
    services: list[str]
    paths: list[str]
    markers: list[str]
    databases: list[str]
    stores: list[str]
    # The runs of tests/conformance/<port>/ the entry's leg makes.
    conformance: list[ConformanceRun] = field(default_factory=list)
    # The other adapter markers whose flags its marker runs also pass, so a
    # test that carries one of them and one of ``markers`` runs too.
    enables: list[str] = field(default_factory=list)

    def matches(self, path: str) -> bool:
        """Return whether a changed file is one of this adapter's paths."""
        return any(_path_matches(path, p) for p in self.paths)


@dataclass
class AdapterManifest:
    """The adapter entries and trigger paths of tests/adapters.toml."""

    __test__ = False  # Prevent pytest from collecting this as a test class

    adapters: list[AdapterEntry]
    trigger_all: list[str]

    def resolve(self, names: list[str]) -> list[AdapterEntry]:
        """Return the runnable adapters with these names.

        A leg name (``redis``) selects every adapter in the leg.

        Raises:
            typer.BadParameter: When a name matches no adapter or leg.
        """
        runnable = [e for e in self.adapters if e.lane in ("pr", "touched")]
        selected: list[AdapterEntry] = []
        for name in names:
            matched = [e for e in runnable if name in (e.name, e.leg)]
            if not matched:
                known = sorted({e.name for e in runnable} | {e.leg for e in runnable})
                raise typer.BadParameter(
                    f"'{name}' is not an adapter or leg; use one of {known}"
                )
            selected.extend(e for e in matched if e not in selected)
        return selected

    def pr_adapters(self) -> list[AdapterEntry]:
        """Return the adapters in the ``pr`` lane."""
        return [e for e in self.adapters if e.lane == "pr"]

    def select(self, changed_files: list[str]) -> list[AdapterEntry]:
        """Return the adapters a PR with these changed files runs.

        Every ``pr`` adapter, plus each ``touched`` adapter whose paths the PR
        changed. A change to a ``[triggers] all`` path runs every adapter that
        has a leg.
        """
        run_all = any(
            _path_matches(f, p) for f in changed_files for p in self.trigger_all
        )
        return [
            e
            for e in self.adapters
            if e.lane == "pr"
            or (
                e.lane == "touched"
                and (run_all or any(e.matches(f) for f in changed_files))
            )
        ]


def _path_matches(path: str, pattern: str) -> bool:
    """Return whether ``path`` matches ``pattern``.

    A pattern ending in "/" is a folder and matches anything under it.
    """
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern


def load_adapter_manifest(path: Path = ADAPTER_MANIFEST) -> AdapterManifest:
    """Read tests/adapters.toml.

    Raises:
        ValueError: When an entry has an unknown lane or a key outside
            ``ADAPTER_ENTRY_KEYS``. The message names the entry.
    """
    with path.open("rb") as f:
        data = tomllib.load(f)

    adapters = []
    for name, raw in data.get("adapters", {}).items():
        # A key the runner does not read, such as a removed one, would
        # otherwise load cleanly and run nothing.
        unknown = sorted(set(raw) - ADAPTER_ENTRY_KEYS)
        if unknown:
            raise ValueError(
                f"Adapter '{name}' in {path.name} has unknown keys {unknown}; "
                f"use only {sorted(ADAPTER_ENTRY_KEYS)}"
            )
        lane = raw.get("lane", "")
        if lane not in ADAPTER_LANES:
            raise ValueError(
                f"Adapter '{name}' in {path.name} has lane '{lane}'; "
                f"use one of {list(ADAPTER_LANES)}"
            )
        adapters.append(
            AdapterEntry(
                name=name,
                lane=lane,
                leg=raw.get("leg", name),
                services=list(raw.get("services", [])),
                paths=list(raw.get("paths", [])),
                markers=list(raw.get("markers", [])),
                databases=list(raw.get("databases", [])),
                stores=list(raw.get("stores", [])),
                conformance=_conformance_runs(name, raw.get("conformance", [])),
                enables=_enabled_markers(name, raw.get("enables", [])),
            )
        )
    _check_enables(adapters)
    return AdapterManifest(
        adapters=adapters,
        trigger_all=list(data.get("triggers", {}).get("all", [])),
    )


def _enabled_markers(name: str, value: object) -> list[str]:
    """Return an entry's ``enables`` value, or raise ``ValueError`` naming it."""
    if not isinstance(value, list) or not all(isinstance(m, str) for m in value):
        raise ValueError(
            f"Adapter '{name}' has enables {value!r}; use a list of marker names"
        )
    return list(value)


def _check_enables(adapters: list[AdapterEntry]) -> None:
    """Raise ``ValueError`` naming the entry when an ``enables`` value is wrong.

    An entry with ``enables`` must have ``markers``, and each name it enables
    must be another entry's marker and not one of its own. Two markers must not
    enable each other.
    """
    known = {m for e in adapters for m in e.markers}
    for entry in adapters:
        if entry.enables and not entry.markers:
            raise ValueError(
                f"Adapter '{entry.name}' has enables but no markers; "
                "enables adds flags to the entry's marker runs"
            )
        for marker in entry.enables:
            if marker in entry.markers:
                raise ValueError(
                    f"Adapter '{entry.name}' enables its own marker '{marker}'"
                )
            if marker not in known:
                raise ValueError(
                    f"Adapter '{entry.name}' enables '{marker}', which is no "
                    f"entry's marker; use one of {sorted(known)}"
                )
    _check_no_mutual_enables(adapters)


def _check_no_mutual_enables(adapters: list[AdapterEntry]) -> None:
    """Raise ``ValueError`` naming the entry when two markers enable each other."""
    # A run leaves out the tests of each run that enables its marker, so two
    # runs that enable each other would both leave out the tests with both.
    enabled = _marker_flags(adapters)
    for entry in adapters:
        for marker, own in itertools.product(entry.enables, entry.markers):
            if f"--{own}" in enabled[marker]:
                raise ValueError(
                    f"Adapter '{entry.name}' enables '{marker}', whose "
                    f"marker run enables '{own}'; only one of the two "
                    "runs can enable the other"
                )


def _registered_adapters(group: str) -> set[str]:
    """Return the adapter names in an entry-point group, without loading any adapter."""
    return {ep.name for ep in metadata.entry_points(group=group)}


def _conformance_runs(name: str, entries: object) -> list[ConformanceRun]:
    """Check an entry's ``conformance`` value and return its runs.

    Each item is a ``"<port>:<adapter>"`` pair, or a table with ``port``,
    ``adapter`` and an optional ``config`` table. A table run is labelled with
    the entry's name. No adapter module is imported.

    Each of these cases raises ``ValueError`` naming the entry:

    - The value is not a list.
    - A pair is not ``"<port>:<adapter>"``.
    - A table has a key other than ``port``, ``adapter`` and ``config``.
    - A ``config`` is not a table, or holds a value JSON cannot write.
    - A run names an unknown port or the port's default adapter.
    - A run names an adapter missing from the port's entry-point group.
    - Two runs of the entry share a suite name.
    """
    if not isinstance(entries, list):
        # A wrong type gets the same ValueError naming the entry as every
        # other bad conformance value.
        raise ValueError(  # noqa: TRY004
            f"Adapter '{name}' has conformance {entries!r}; "
            "use a list of '<port>:<adapter>' pairs or "
            "{ port, adapter, config } tables"
        )
    runs = [_conformance_run(name, item) for item in entries]
    names = [run.name for run in runs]
    repeated = sorted({run_name for run_name in names if names.count(run_name) > 1})
    if repeated:
        # Suites are deduplicated by name, so a second run with the same name
        # would never run.
        raise ValueError(
            f"Adapter '{name}' lists two conformance runs named {repeated}; "
            "list each port and adapter once"
        )
    return runs


def _conformance_run(name: str, item: object) -> ConformanceRun:
    """Return the run one ``conformance`` item describes, checked."""
    if not isinstance(item, dict):
        _check_conformance_pair(name, item)
        port, _, adapter = str(item).partition(":")
        return ConformanceRun(port, adapter)

    unknown = sorted(set(item) - {"port", "adapter", "config"})
    if unknown:
        raise ValueError(
            f"Adapter '{name}' has conformance table {item!r} with unknown keys "
            f"{unknown}; use port, adapter and config"
        )
    config = item.get("config")
    if config is not None and not isinstance(config, dict):
        raise ValueError(
            f"Adapter '{name}' has conformance config {config!r}; use a table"
        )
    pair = f"{item.get('port', '')}:{item.get('adapter', '')}"
    _check_conformance_pair(name, pair)
    return ConformanceRun(
        port=item["port"],
        adapter=item["adapter"],
        config=_config_json(name, config) if config is not None else None,
        label=name,
    )


def _config_json(name: str, config: dict[str, object]) -> str:
    """Return ``config`` as JSON, or raise ``ValueError`` naming the entry."""
    try:
        return json.dumps(config, sort_keys=True)
    # TOML dates and times have no JSON form.
    except TypeError as exc:
        raise ValueError(
            f"Adapter '{name}' has conformance config {config!r} that JSON "
            f"cannot write: {exc}"
        ) from exc


def _check_conformance_pair(name: str, pair: object) -> None:
    """Raise ``ValueError`` naming the entry unless ``pair`` is a valid pair."""
    port, _, adapter = str(pair).partition(":")
    if not isinstance(pair, str) or not port or not adapter:
        raise ValueError(
            f"Adapter '{name}' has conformance pair {pair!r}; use '<port>:<adapter>'"
        )
    group = CONFORMANCE_PORT_GROUPS.get(port)
    if group is None:
        raise ValueError(
            f"Adapter '{name}' has conformance port '{port}'; "
            f"use one of {list(CONFORMANCE_PORTS)}"
        )
    if adapter == CONFORMANCE_DEFAULT_ADAPTERS[port]:
        raise ValueError(
            f"Adapter '{name}' has conformance pair '{pair}'; the core run "
            f"already runs the {port} suite on '{adapter}'"
        )
    registered = _registered_adapters(group)
    if not registered:
        raise ValueError(
            f"Adapter '{name}' has conformance pair '{pair}', but no adapter is "
            f"registered in {group}, so the package metadata is missing; "
            "run `uv sync`"
        )
    if _provider_of(port, adapter) not in registered:
        raise ValueError(
            f"Adapter '{name}' has conformance adapter '{adapter}', "
            f"which is not registered in {group}; use one of {sorted(registered)}"
        )


def conformance_run(runner: TestRunner, run: ConformanceRun) -> list[str]:
    """Build the pytest command of one conformance run."""
    flags = [f"tests/conformance/{run.port}", "--port", run.port]
    flags += ["--adapter", run.adapter]
    if run.config is not None:
        flags += ["--adapter-config", run.config]
    return runner.build_test_command(extra_flags=flags)


def build_conformance_suites(
    runner: TestRunner, adapters: list[AdapterEntry]
) -> list[TestSuite]:
    """Build the conformance runs these adapters list, once each."""
    runs: dict[str, ConformanceRun] = {}
    for entry in adapters:
        for run in entry.conformance:
            runs.setdefault(run.name, run)
    return [conformance_suite(runner, run) for run in runs.values()]


def conformance_suite(runner: TestRunner, run: ConformanceRun) -> TestSuite:
    """Build the coverage-wrapped suite of one conformance run."""
    return TestSuite(
        run.name,
        runner.build_coverage_command(conformance_run(runner, run)),
        shared_database=run.shared_database,
    )


def build_full_conformance_suites(runner: TestRunner) -> list[TestSuite]:
    """Build the conformance suites of ``-c FULL``, for every adapter not "off"."""
    adapters = load_adapter_manifest().adapters
    return build_conformance_suites(runner, [e for e in adapters if e.lane != "off"])


def build_adapter_matrix(
    adapters: list[AdapterEntry],
) -> dict[str, list[dict[str, str]]]:
    """Group adapters into CI legs, one per ``leg``, for a GitHub Actions matrix.

    Each leg carries the ``protean test`` arguments that run it.
    """
    legs: dict[str, dict[str, list[str]]] = {}
    for entry in adapters:
        leg = legs.setdefault(entry.leg, {"adapters": [], "services": []})
        leg["adapters"].append(entry.name)
        leg["services"].extend(s for s in entry.services if s not in leg["services"])
    return {
        "include": [
            {
                "leg": name,
                "adapters": " ".join(leg["adapters"]),
                "services": " ".join(leg["services"]),
                "test-args": " ".join(
                    ["-c", "PR", "--no-core"]
                    + [arg for a in leg["adapters"] for arg in ("-a", a)]
                ),
            }
            for name, leg in legs.items()
        ]
    }


def build_adapter_suites(
    runner: TestRunner, adapters: list[AdapterEntry]
) -> list[TestSuite]:
    """Build the coverage-wrapped pytest runs for these adapters, without repeats.

    They are the runs ``-c FULL`` makes for the adapters: a marker run (``-m redis
    --redis``), the marked database tests on each of ``databases``, the
    event-store suite on each of ``stores``, and the conformance runs. A marker run selects only the tests that carry its own
    marker. It also passes the flag of every marker that an adapter with its
    marker ``enables`` (``-m redis --redis --postgresql``). It leaves out a test
    that another marker run in these suites already runs with its flag
    (``-m "postgresql and not redis"``).
    """
    suites: list[TestSuite] = []
    seen: set[str] = set()
    marker_flags = _marker_flags(adapters)
    expressions = _marker_expressions(marker_flags)

    def add(name: str, pytest_cmd: list[str]) -> None:
        if name not in seen:
            seen.add(name)
            suites.append(TestSuite(name, runner.build_coverage_command(pytest_cmd)))

    for entry in adapters:
        for marker in entry.markers:
            add(
                f"Marker: {marker}",
                runner.build_test_command(
                    marker=expressions[marker],
                    extra_flags=[*marker_flags[marker], "tests"],
                ),
            )
        for db in entry.databases:
            add(
                f"Database: {db}",
                runner.build_test_command(
                    marker=DATABASE_MARKER_EXPRESSION, extra_flags=[f"--db={db}"]
                ),
            )
        for store in entry.stores:
            add(
                f"Event Store: {store}",
                runner.build_test_command("eventstore", f"--store={store}"),
            )
    suites.extend(build_conformance_suites(runner, adapters))
    return suites


def _marker_flags(adapters: list[AdapterEntry]) -> dict[str, list[str]]:
    """Return the flags of each marker run.

    A run passes ``--<marker>`` first. Then it passes the flags that the marker's
    adapters enable, in the order the adapters list them.
    """
    # Collected over every adapter: two adapters can share a marker run, and
    # only the first one's suite is kept.
    enabled: dict[str, list[str]] = {}
    for entry in adapters:
        for marker in entry.markers:
            names = enabled.setdefault(marker, [])
            names.extend(m for m in entry.enables if m not in names)
    return {
        marker: [f"--{m}" for m in [marker, *names]]
        for marker, names in enabled.items()
    }


def _marker_expressions(marker_flags: dict[str, list[str]]) -> dict[str, str]:
    """Return the ``-m`` expression of each marker run.

    The expression selects the marker and leaves out each marker whose run
    already passes its flag. A test with both markers thus runs once.
    """
    expressions: dict[str, str] = {}
    for marker in marker_flags:
        others = [
            other
            for other, flags in marker_flags.items()
            if other != marker and f"--{marker}" in flags
        ]
        expressions[marker] = " and not ".join([marker, *others])
    return expressions


def run_pr_lane(
    runner: TestRunner,
    adapters: list[AdapterEntry],
    core_workers: str | None,
    shard: str | None = None,
) -> int:
    """Run the PR lane: CORE and the adapter suites, one after another, under coverage.

    A ``core_workers`` of None leaves CORE out. ``shard`` limits CORE to one part
    of its test files. Coverage data stays when a suite
    fails. CI can then still upload it.
    """
    start_time = time.time()
    runner.erase_coverage()

    suites = []
    if core_workers is not None:
        core = runner.build_coverage_command(
            runner.build_core_command(core_workers, shard=shard)
        )
        suites.append(TestSuite("CORE", core))
    suites.extend(build_adapter_suites(runner, adapters))

    for suite in suites:
        runner.track_exit_code(runner.run_single_suite(suite))

    runner._finalize_coverage_and_timing(start_time)
    return runner.exit_status


app = typer.Typer()


def validate_workers(value: str) -> str:
    """Accept a worker count, or a pytest-xdist keyword (``auto``, ``logical``)."""
    value = value.strip().lower()
    if value.isascii() and value.isdigit():
        return str(int(value))
    if value in ("auto", "logical"):
        return value
    raise typer.BadParameter(
        f"'{value}' is not a worker count; use a number, 'auto' or 'logical'"
    )


def validate_category(value: str) -> str:
    """Return the category in upper case, or "CORE" for None.

    An unknown category raises ``typer.BadParameter``.
    """
    if value is None:
        return "CORE"

    try:
        RunCategory(value.upper())
        return value.upper()
    except ValueError as e:
        valid_categories = [cat.value for cat in RunCategory]
        raise typer.BadParameter(f"'{value}' is not one of {valid_categories}") from e


@app.callback(invoke_without_command=True)
def test(
    ctx: typer.Context,
    category: Annotated[
        str,
        typer.Option(
            "-c",
            "--category",
            help="Test category to run",
            callback=validate_category,
        ),
    ] = "CORE",
    sequential: Annotated[
        bool,
        typer.Option(
            "--sequential", help="Run tests sequentially instead of in parallel"
        ),
    ] = False,
    workers: Annotated[
        str,
        typer.Option(
            "-n",
            "--workers",
            envvar="PROTEAN_TEST_WORKERS",
            help=(
                "Worker processes for the core suite in CORE and PR, and for "
                "the tests that need no service in FULL and COVERAGE: a "
                "number, 'auto' or 'logical'. 0 runs them in one process. "
                "EVENTSTORE, DATABASE and BROKER ignore this option."
            ),
        ),
    ] = DEFAULT_CORE_WORKERS,
    adapter: Annotated[
        list[str] | None,
        typer.Option(
            "-a",
            "--adapter",
            help=(
                "PR category only: an adapter or leg from tests/adapters.toml to "
                "run, in place of the adapters every PR runs. Repeat it for more."
            ),
        ),
    ] = None,
    no_core: Annotated[
        bool,
        typer.Option(
            "--no-core",
            help=(
                "PR and FULL categories only: skip the CORE suite in PR, and the "
                "tests that need no service in FULL."
            ),
        ),
    ] = False,
    no_adapters: Annotated[
        bool,
        typer.Option(
            "--no-adapters", help="PR category only: skip the adapter suites."
        ),
    ] = False,
    no_coverage: Annotated[
        bool,
        typer.Option(
            "--no-coverage",
            help="FULL category only: run the suites without measuring coverage.",
        ),
    ] = False,
    shard: Annotated[
        str | None,
        typer.Option(
            "--shard",
            metavar="N/TOTAL",
            help=(
                "CORE and PR categories only: split the core test files into "
                "TOTAL parts and run part N, such as 1/2."
            ),
        ),
    ] = None,
    affected: Annotated[
        str | None,
        typer.Option(
            "--affected",
            metavar="BASE",
            help=(
                "CORE category only: run the tests that the changes since the "
                "commit BASE can affect."
            ),
        ),
    ] = None,
    map_dir: Annotated[
        Path | None,
        typer.Option(
            "--map-dir",
            help="With --affected: the folder that holds the maps. "
            "The default is .test-map/ at the repo root, after a download of "
            "newer maps from main.",
        ),
    ] = None,
    list_tests: Annotated[
        bool,
        typer.Option(
            "--list",
            help=(
                "With --affected: print each selected test with the rule that "
                "selected it, and each changed non-Python file that selects no "
                "test, with the reason. Run nothing."
            ),
        ),
    ] = False,
) -> None:
    """[Framework development] Run tests with various configurations and coverage options.

    Contributors to Protean run this command. It drives the framework's own
    pytest suite and hardcodes framework-repo paths. It is not meant for
    application projects.

    ``-c PR`` runs what a PR's CI runs: CORE and the adapter suites from
    tests/adapters.toml, under coverage.
    """
    if no_coverage and (ctx.invoked_subcommand is not None or category != "FULL"):
        raise typer.BadParameter(
            "works only with the FULL category", param_hint="--no-coverage"
        )
    _check_affected_options(ctx, category, affected, map_dir, list_tests)
    if shard is not None:
        _check_shard_option(ctx, category, affected, no_core)

    # A subcommand (``test-adapter``, ``select-adapters``) runs on its own.
    if ctx.invoked_subcommand is not None:
        return

    runner = TestRunner(measure_coverage=not no_coverage)

    match category:
        case "EVENTSTORE" | "DATABASE" | "BROKER":
            exit_code = runner.run_category_tests(category)

        case "FULL":
            exit_code = runner.run_full_suite(
                sequential, _core_workers(sequential, workers), core=not no_core
            )

        case "COVERAGE":
            exit_code = _run_coverage_category(runner, sequential, workers)

        case "PR":
            exit_code = _run_pr_category(
                runner, sequential, workers, adapter, no_core, no_adapters, shard
            )

        case _ if affected is not None:  # CORE, limited to the affected tests
            exit_code = _run_affected(
                runner,
                affected,
                map_dir,
                _core_workers(sequential, workers),
                list_tests,
            )

        case _:  # CORE
            print("Running core tests…")
            core_command = runner.build_core_command(
                _core_workers(sequential, workers), shard=shard
            )
            exit_code = runner.run_command(core_command)

    if exit_code != 0:
        raise typer.Exit(code=exit_code)


def _core_workers(sequential: bool, workers: str) -> str:
    """Return the worker count for the core suite: ``"0"`` when sequential."""
    return "0" if sequential else validate_workers(workers)


def _check_shard_option(
    ctx: typer.Context, category: str, affected: str | None, no_core: bool
) -> None:
    runs_core = category in ("CORE", "PR") and affected is None and not no_core
    if ctx.invoked_subcommand is not None or not runs_core:
        raise typer.BadParameter(
            "works only when the CORE or PR category runs the whole core suite",
            param_hint="--shard",
        )


def _check_affected_options(
    ctx: typer.Context,
    category: str,
    affected: str | None,
    map_dir: Path | None,
    list_tests: bool,
) -> None:
    if affected is None:
        for given, option in ((map_dir, "--map-dir"), (list_tests, "--list")):
            if given:
                raise typer.BadParameter(
                    "works only with --affected", param_hint=option
                )
    elif ctx.invoked_subcommand is not None or category != "CORE":
        raise typer.BadParameter(
            "works only with the CORE category", param_hint="--affected"
        )


def _current_checkout() -> Path | None:
    """Return the root of the git checkout that holds the current folder."""
    cmd = ["git", "rev-parse", "--show-toplevel"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 else None


def _run_affected(
    runner: TestRunner, base: str, map_dir: Path | None, workers: str, list_tests: bool
) -> int:
    """Run or list the core tests that the changes since `base` can affect.

    Returns the exit code of pytest when it runs the tests, 0 when it lists them or no
    test is affected, and 1 when collecting the tests to select fails.
    """
    checkout = _current_checkout()
    if checkout not in (None, REPO_ROOT.resolve()):
        raise typer.BadParameter(
            f"protean is installed from {REPO_ROOT}, and the current folder is in "
            f"{checkout}",
            param_hint="--affected",
        )
    try:
        selection = select_tests(REPO_ROOT, base, map_dir)
        if isinstance(selection, FullSuite):
            # The line goes out before pytest writes to the same output.
            print(f"Full core suite: {selection.reason}", flush=True)
            if list_tests:
                _print_tests(dict.fromkeys(collect_tests(REPO_ROOT), "full core suite"))
                return 0
            return runner.run_command(runner.build_core_command(workers), cwd=REPO_ROOT)
    except UnknownRevisionError as exc:
        raise typer.BadParameter(str(exc), param_hint="--affected") from exc
    except CollectionError as exc:
        print(f"Collecting the tests failed:\n{exc}")
        return 1

    if list_tests:
        for file, reason in selection.files_without_tests.items():
            print(f"No test for {file}: {reason}")
        _print_tests(selection.tests)
        return 0
    if not selection.tests:
        print(f"No core test is affected by the changes since {base}.")
        return 0

    print(f"Running {len(selection.tests)} affected core tests…", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        exit_code = runner.run_command(
            [
                *runner.build_core_command(workers),
                *("-p", PLUGIN),
                write_selection(Path(folder), selection.tests),
            ],
            cwd=REPO_ROOT,
        )
    if exit_code == NO_TESTS_EXIT_CODE:
        print("No selected test was collected.")
    return exit_code


def _print_tests(tests: Mapping[str, str]) -> None:
    for test in sorted(tests):
        print(f"{test}\t{tests[test]}")


def _run_coverage_category(runner: TestRunner, sequential: bool, workers: str) -> int:
    """Run the full suite, then the diff-coverage report when it passes."""
    exit_code = runner.run_full_suite(sequential, _core_workers(sequential, workers))
    if exit_code == 0:
        runner.generate_diff_coverage_report()
    else:
        print("\n❌ Tests failed – skipping diff-cover report.")
    return exit_code


def _run_pr_category(
    runner: TestRunner,
    sequential: bool,
    workers: str,
    adapter: list[str] | None,
    no_core: bool,
    no_adapters: bool,
    shard: str | None,
) -> int:
    """Run the PR lane: CORE and the chosen adapter suites, unless skipped."""
    if no_core and no_adapters:
        raise typer.BadParameter(
            "--no-core and --no-adapters together leave nothing to run"
        )
    manifest = load_adapter_manifest()
    adapters = []
    if not no_adapters:
        adapters = manifest.resolve(adapter) if adapter else manifest.pr_adapters()
    core_workers = None
    if not no_core:
        core_workers = _core_workers(sequential, workers)
    return run_pr_lane(runner, adapters, core_workers, shard=shard)


@app.command("select-adapters")
def select_adapters(
    changed_files: Annotated[
        Path,
        typer.Argument(
            help="A file listing the PR's changed files, one path per line.",
            exists=True,
            dir_okay=False,
        ),
    ],
) -> None:
    """[Framework development] Print the CI adapter matrix for a PR, as JSON.

    The ``Adapters`` job in ci.yml runs this on the files the PR changed. Every
    ``pr`` adapter runs, plus each ``touched`` adapter whose paths changed.
    """
    files = [
        line.strip()
        for line in changed_files.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    manifest = load_adapter_manifest()
    print(json.dumps(build_adapter_matrix(manifest.select(files))))


# The per-port conformance suites. They are not in the wheel, so the command
# needs a source checkout.
CONFORMANCE_DIR = REPO_ROOT / "tests" / "conformance"

CHECKOUT_HINT = " The conformance suites need a Protean source checkout."
NO_TESTS_COLLECTED = "no tests collected"

# The configuration key ``--uri`` sets for each port's adapter.
URI_KEYS = {
    "database": "database_uri",
    "broker": "URI",
    "cache": "URI",
    "event_store": "database_uri",
}

# The URI an adapter with no default of its own gets when ``--uri`` and
# ``--config`` leave it unset. Without a ``database_uri`` the sql event store
# shares the ``default`` database, and the capability probe's ``default`` is
# the memory provider, which the store rejects. The probe needs a URI before
# the suite's own default applies, and the pytest rows then use the same file.
DEFAULT_URIS = {
    ("event_store", "sql"): "sqlite:///"
    + str(Path(tempfile.gettempdir()) / f"protean-test-adapter-sql-{os.getpid()}.db"),
}

# The first row of a port report: the tests that need no capability flag.
UNMARKED_ROW = "unmarked"


@dataclass
class CapabilityResult:
    """The outcome of one capability's test run, as one report row."""

    __test__ = False  # Prevent pytest from collecting this as a test class

    name: str
    status: str  # "PASS", "FAIL", "SKIP"
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    total: int = 0
    reason: str = ""


def _run_capability_command(name: str, cmd: list[str]) -> CapabilityResult:
    """Run one pytest command and return its result as the row ``name``.

    Exit code 0 is PASS, unless the summary counts only skipped tests, which
    is SKIP with the reason ``all N tests skipped``. Exit code 5 (no tests
    collected) is SKIP, and any other exit code is FAIL. A FAIL with no
    summary line takes the last line pytest wrote as its reason.
    """
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    counts = _parse_summary_counts(result.stdout)
    passed, failed, errors, skipped, xfailed_or_xpassed = counts
    counts_any = any(counts)

    total = passed + failed + errors

    if (
        result.returncode == 0
        and total == 0
        and xfailed_or_xpassed == 0
        and skipped > 0
    ):
        return CapabilityResult(
            name=name,
            status="SKIP",
            skipped=skipped,
            reason=f"all {skipped} tests skipped",
        )

    if result.returncode == 0:
        status = "PASS"
    elif result.returncode == NO_TESTS_EXIT_CODE:
        status = "SKIP"
        return CapabilityResult(
            name=name,
            status=status,
            reason=NO_TESTS_COLLECTED,
        )
    else:
        status = "FAIL"

    return CapabilityResult(
        name=name,
        status=status,
        passed=passed,
        failed=failed,
        errors=errors,
        skipped=skipped,
        total=total,
        # With no summary line, pytest stopped early, for example on a usage error.
        reason=_last_output_line(result) if status == "FAIL" and not counts_any else "",
    )


def _last_output_line(result: "subprocess.CompletedProcess[str]") -> str:
    """Return the last non-blank line pytest wrote, from stderr first."""
    for stream in (result.stderr, result.stdout):
        lines = [line.strip() for line in (stream or "").splitlines()]
        lines = [line for line in lines if line]
        if lines:
            return lines[-1]
    return ""


def _parse_summary_counts(stdout: str) -> tuple[int, int, int, int, int]:
    """Return the passed, failed, error, skipped and xfailed-or-xpassed counts.

    The counts come from pytest's final summary line. The parse ignores a
    ``deselected`` count. A count missing from the summary is 0. Output with no
    summary line gives all zeros.
    """
    for line in reversed(stdout.splitlines()):
        match = _SUMMARY_RE.match(_ANSI_RE.sub("", line).strip())
        if match is None:
            continue
        counts = {
            label: int(count)
            for count, label in re.findall(r"(\d+) (\w+)", match.group("body"))
        }
        return (
            counts.get("passed", 0),
            counts.get("failed", 0),
            counts.get("errors", counts.get("error", 0)),
            counts.get("skipped", 0),
            counts.get("xfailed", 0) + counts.get("xpassed", 0),
        )
    return 0, 0, 0, 0, 0


def _print_conformance_report(
    provider_name: str,
    provider_class_name: str,
    results: list[CapabilityResult],
    skipped_markers: list[str],
) -> None:
    """Print the conformance report table and its totals."""
    header = f"Conformance Report: {provider_name}"
    print(f"\n{header}")
    print("=" * len(header))
    print()
    print(f"{'Capability':<24} {'Status':<10} {'Tests'}")
    print("-" * 56)

    total_passed = 0
    total_failed = 0
    total_errors = 0
    capabilities_passed = 0
    capabilities_failed = 0

    for r in results:
        if r.status == "PASS":
            test_info = f"{r.passed}/{r.total}"
            capabilities_passed += 1
        elif r.status == "FAIL":
            test_info = f"{r.passed}/{r.total} ({r.failed} failed"
            if r.errors:
                test_info += f", {r.errors} errors"
            test_info += ")"
            if r.reason:
                test_info += f" {r.reason}"
            capabilities_failed += 1
        else:
            test_info = f"({r.reason})" if r.reason else ""

        total_passed += r.passed
        total_failed += r.failed
        total_errors += r.errors

        print(f"{r.name:<24} {r.status:<10} {test_info}")

    for marker in skipped_markers:
        print(f"{marker:<24} {'SKIP':<10} (not declared)")

    print("-" * 56)
    skip_count = len(skipped_markers)
    print(
        f"Total: {total_passed} passed, {total_failed} failed, "
        f"{total_errors} errors, {skip_count} capabilities skipped"
    )
    print()


@app.command("test-adapter")
def test_adapter(
    provider: Annotated[
        str,
        typer.Option(
            help=(
                "Registered adapter name of the port (e.g. memory, postgresql, "
                "redis), or a database target such as mariadb or "
                "postgresql_psycopg2"
            )
        ),
    ],
    uri: Annotated[
        str,
        typer.Option(
            help=(
                "Connection URI of the adapter, required by an adapter with no "
                "default URI such as redis. Sets database_uri for database and "
                "event_store, URI for broker and cache, and wins over the same "
                "key in --config."
            )
        ),
    ] = "",
    capabilities: Annotated[
        str | None,
        typer.Option(
            help=(
                "Comma-separated capability flag names of the port to test "
                "(default: every flag; undeclared ones are reported as SKIP)"
            )
        ),
    ] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
    test_dir: Annotated[
        str | None,
        typer.Option(
            help=(
                "Deprecated. Path to the database conformance suite "
                "(default: tests/conformance/database); --port database only"
            ),
        ),
    ] = None,
    port: Annotated[
        str,
        typer.Option(
            help="Port whose suite runs: database, broker, cache or event_store"
        ),
    ] = "database",
    config: Annotated[
        str | None,
        typer.Option(help=("JSON object merged into the adapter configuration.")),
    ] = None,
) -> None:
    """[Framework development] Run a port's conformance test suite against an adapter.

    Contributors run this command to build or validate an adapter against
    Protean's own conformance tests. Application projects do not use it. It
    needs a Protean source checkout, because the installed package leaves out
    the conformance suites.

    ``--port`` picks the port, and ``--provider`` names the adapter registered
    for that port. On ``database``, ``--provider`` also takes a target that the
    repository configures, such as ``postgresql_psycopg2`` or ``mariadb``. The
    suite runs once for the tests that need no flag (the ``unmarked`` row),
    then once per capability flag. A flag the adapter does not declare is
    reported as SKIP.

    Examples:
        protean test test-adapter --provider=memory

        protean test test-adapter --provider=postgresql --uri="postgresql://localhost/test"

        protean test test-adapter --provider=memory --capabilities=CRUD,TRANSACTIONS

        protean test test-adapter --port=event_store --provider=memory

        protean test test-adapter --port=broker --provider=redis --uri="redis://localhost:6379/0"

        protean test test-adapter --port=cache --provider=redis --uri="redis://localhost:6379/0" --config='{"TTL": 60}' -v
    """
    _check_port(port)
    overrides = _parse_config_option(config)
    _check_test_dir(port, test_dir)
    adapter_config = _adapter_config(port, provider, uri, overrides)
    suite_dir = Path(test_dir) if test_dir else None
    capabilities = _replace_deprecated_marker_names(port, capabilities)

    _test_port_adapter(port, provider, adapter_config, capabilities, verbose, suite_dir)


def _check_port(port: str) -> None:
    """Raise ``typer.Exit(1)`` with the valid ports when ``port`` is not one."""
    if port not in CONFORMANCE_PORTS:
        valid = ", ".join(sorted(CONFORMANCE_PORTS))
        print(f"Error: Unknown port '{port}'. Valid ports: {valid}")
        raise typer.Exit(code=1)


def _parse_config_option(config: str | None) -> dict[str, Any]:
    """Parse the ``--config`` value, and exit 1 unless it is a JSON object."""
    if config is None:
        return {}
    try:
        value = json.loads(config)
    except json.JSONDecodeError as e:
        print(f"Error: --config is not valid JSON: {e}")
        raise typer.Exit(code=1) from e
    if not isinstance(value, dict):
        print(f"Error: --config must be a JSON object, got {type(value).__name__}")
        raise typer.Exit(code=1)
    return value


def _adapter_config(
    port: str, provider: str, uri: str, overrides: dict[str, Any]
) -> dict[str, Any]:
    """Return the adapter configuration: ``overrides``, the URI and the provider.

    ``--uri`` sets the port's URI key over the same key in ``overrides``, and
    the ``provider`` key names the registered adapter under test. When neither
    sets the URI key, an adapter in ``DEFAULT_URIS`` gets its default URI there.
    On ``database``, the configuration starts from the repository's row for
    ``provider``, and a target name resolves to the adapter it configures.
    """
    base: dict[str, Any] = {}
    if port == "database":
        base = copy.deepcopy(_builtin_adapter_configs().get((port, provider), {}))
    adapter_config: dict[str, Any] = {
        **base,
        **overrides,
        "provider": _provider_of(port, provider),
    }
    if uri:
        adapter_config[URI_KEYS[port]] = uri
    elif (port, provider) in DEFAULT_URIS:
        adapter_config.setdefault(URI_KEYS[port], DEFAULT_URIS[(port, provider)])
    return adapter_config


def _warn_deprecated_option(slug: str, subject: str) -> None:
    """Emit the registered deprecation ``slug`` so the CLI user sees it."""
    with visible_deprecations():
        warn_from_registry(slug, subject, stacklevel=3)


# The flags each pytest marker of the database suite stood for, read when
# ``--capabilities`` names a marker. Remove in 0.21.0, with the deprecation
# ``test_adapter_marker_capabilities``.
_DEPRECATED_DATABASE_MARKER_FLAGS: dict[str, list[str]] = {
    "basic_storage": ["CRUD", "FILTER", "BULK_OPERATIONS", "ORDERING"],
    "transactional": ["TRANSACTIONS", "SIMULATED_TRANSACTIONS"],
    "atomic_transactions": ["TRANSACTIONS"],
    "raw_queries": ["RAW_QUERIES"],
    "schema_management": ["SCHEMA_MANAGEMENT"],
    "native_json": ["NATIVE_JSON"],
    "native_array": ["NATIVE_ARRAY"],
}


def _replace_deprecated_marker_names(port: str, capabilities: str | None) -> str | None:
    """Replace each old marker name in ``capabilities`` with the flags it stood for.

    Warns once per marker name. Only ``database`` had marker names. Raises
    ``typer.Exit(1)`` when ``capabilities`` holds an empty name.
    """
    if port != "database" or not capabilities:
        return capabilities
    given = [c.strip() for c in capabilities.split(",")]
    if "" in given:
        print(f"Error: --capabilities holds an empty name: '{capabilities}'")
        raise typer.Exit(code=1)
    names: list[str] = []
    for name in given:
        flags = _DEPRECATED_DATABASE_MARKER_FLAGS.get(name)
        if flags is None:
            names.append(name)
            continue
        _warn_deprecated_option(
            "test_adapter_marker_capabilities",
            f"The `--capabilities` name `{name}` of `protean test test-adapter`",
        )
        names.extend(flags)
    return ",".join(dict.fromkeys(names))


def _builtin_adapter_configs() -> dict[tuple[str, str], dict[str, Any]]:
    """Return the repository's configuration of each adapter and target.

    Empty when the checkout holds no ``tests/conformance/adapter_configs.py``.
    """
    if not (CONFORMANCE_DIR / "adapter_configs.py").is_file():
        return {}
    # ``tests`` imports only with the repository root on the path, and the
    # console script does not put it there.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from tests.conformance.adapter_configs import (  # noqa: PLC0415
        BUILTIN_ADAPTER_CONFIGS,
    )

    return BUILTIN_ADAPTER_CONFIGS


def _provider_of(port: str, name: str) -> str:
    """Return the registered adapter ``name`` configures: its own, or a target's."""
    if port != "database":
        return name
    provider: str = (
        _builtin_adapter_configs().get((port, name), {}).get("provider", name)
    )
    return provider


def _check_test_dir(port: str, test_dir: str | None) -> None:
    """Warn that ``--test-dir`` is deprecated when it is given.

    Raises ``typer.Exit(1)`` when it is given for a port other than ``database``.
    """
    if test_dir is None:
        return
    _warn_deprecated_option(
        "test_adapter_test_dir",
        "The `--test-dir` option of `protean test test-adapter`",
    )
    if port != "database":
        print("Error: --test-dir applies to --port database only.")
        raise typer.Exit(code=1)


@dataclass
class PortSuite:
    """One port's conformance suite, run against one adapter."""

    port: str
    adapter: str
    adapter_config: dict[str, Any]
    suite_dir: Path


def _test_port_adapter(
    port: str,
    provider: str,
    adapter_config: dict[str, Any],
    capabilities: str | None,
    verbose: bool,
    suite_dir: Path | None = None,
) -> None:
    """Run ``tests/conformance/<port>``, or ``suite_dir``, once per row and print the report.

    Raises ``typer.Exit(1)`` when a row fails, when no row collects a test, or
    when the suite, the adapter or a requested flag is missing.
    """
    suite = PortSuite(
        port, provider, adapter_config, _conformance_suite_dir(port, suite_dir)
    )
    flag_class = _port_flag_class(port)
    requested = _requested_port_flags(flag_class, capabilities)
    _check_registered(port, provider)
    declared, class_name = _load_port_capabilities(suite)
    rows_to_run, rows_to_skip = _plan_port_rows(flag_class, declared, requested)
    rows_to_run = _suite_rows(suite, rows_to_run)

    if not rows_to_run:
        print(f"No applicable capabilities to test for adapter '{provider}'.")
        _print_conformance_report(provider, class_name, [], rows_to_skip)
        raise typer.Exit(code=0)

    print(
        f"Running {port} conformance tests for adapter '{provider}' ({class_name})..."
    )
    print(f"Capabilities to test: {', '.join(rows_to_run)}")
    if rows_to_skip:
        print(f"Capabilities to skip: {', '.join(rows_to_skip)}")
    print()

    results = _run_port_rows(suite, rows_to_run, verbose)
    _print_conformance_report(provider, class_name, results, rows_to_skip)

    if any(r.status == "FAIL" for r in results):
        raise typer.Exit(code=1)
    if results and all(r.reason == NO_TESTS_COLLECTED for r in results):
        print(f"Error: No row collected a test from {suite.suite_dir}.")
        raise typer.Exit(code=1)


def _conformance_suite_dir(port: str, given: Path | None = None) -> Path:
    """Return ``given`` or ``tests/conformance/<port>``, or exit 1 when it is missing."""
    suite_dir = given or CONFORMANCE_DIR / port
    if not suite_dir.is_dir():
        # A folder the user gave is not the checkout's, so the hint does not apply.
        hint = "" if given else CHECKOUT_HINT
        print(f"Error: Conformance suite not found: {suite_dir}.{hint}")
        raise typer.Exit(code=1)
    return suite_dir


def _port_flag_class(port: str) -> type[Flag]:
    """Return the capability flag class of ``port``."""
    from protean.port.broker import BrokerCapabilities  # noqa: PLC0415
    from protean.port.cache import CacheCapabilities  # noqa: PLC0415
    from protean.port.database import DatabaseCapabilities  # noqa: PLC0415
    from protean.port.event_store import EventStoreCapabilities  # noqa: PLC0415

    flag_classes: dict[str, type[Flag]] = {
        "database": DatabaseCapabilities,
        "broker": BrokerCapabilities,
        "cache": CacheCapabilities,
        "event_store": EventStoreCapabilities,
    }
    return flag_classes[port]


def _port_registry(port: str) -> "AdapterRegistry[Any]":
    """Return the adapter registry of ``port``."""
    from protean.infra.registry import (  # noqa: PLC0415
        brokers,
        caches,
        databases,
        event_stores,
    )

    registries: dict[str, AdapterRegistry[Any]] = {
        "database": databases,
        "broker": brokers,
        "cache": caches,
        "event_store": event_stores,
    }
    return registries[port]


def _check_registered(port: str, provider: str) -> None:
    from protean.exceptions import ConfigurationError  # noqa: PLC0415

    try:
        _port_registry(port).get(_provider_of(port, provider))
    except ConfigurationError as e:
        print(f"Error: {e}")
        raise typer.Exit(code=1) from e


def _requested_port_flags(
    flag_class: type[Flag], capabilities: str | None
) -> list[Flag] | None:
    """Parse ``--capabilities`` into single flags of ``flag_class``, in definition order.

    A named set, such as ``BASIC``, stands for each flag in it. Raises
    ``typer.Exit(1)`` with the valid flag names on an unknown name.
    """
    if not capabilities:
        return None
    selected = flag_class(0)
    for name in (c.strip() for c in capabilities.split(",")):
        if name not in flag_class.__members__:
            valid = ", ".join(str(flag.name) for flag in flag_class)
            print(f"Error: Unknown capability '{name}'. Valid capabilities: {valid}")
            raise typer.Exit(code=1)
        selected |= flag_class[name]
    return [flag for flag in flag_class if flag in selected]


def _configure_port(
    domain: "Domain", port: str, adapter_config: dict[str, Any]
) -> None:
    """Make ``adapter_config`` the default adapter of ``port`` in ``domain``."""
    match port:
        case "database":
            domain.config["databases"]["default"] = adapter_config
        case "broker":
            domain.config["brokers"]["default"] = adapter_config
        case "cache":
            domain.config["caches"]["default"] = adapter_config
        case _:
            domain.config["event_store"] = adapter_config


def _port_adapter(domain: "Domain", port: str) -> Any:
    """Return the adapter of ``port`` that ``domain`` built."""
    match port:
        case "database":
            # The database container holds a ``Database`` service around the adapter.
            return domain.databases["default"]._adapter
        case "broker":
            return domain.brokers["default"]
        case "cache":
            # The cache container holds a ``Cache`` service around the adapter.
            return domain.caches["default"]._adapter
        case _:
            return domain.event_store._adapter


def _load_port_capabilities(suite: PortSuite) -> tuple[Flag, str]:
    """Return the flags the adapter declares and its class name.

    Raises ``typer.Exit(1)`` with a message when the adapter does not initialize.
    """
    from protean.domain import Domain  # noqa: PLC0415

    domain = Domain(name="ConformanceTest")
    try:
        # The domain adds keys to the configuration it is given, and the
        # pytest runs need the configuration as the user gave it.
        _configure_port(domain, suite.port, copy.deepcopy(suite.adapter_config))
        domain._initialize()

        with domain.domain_context():
            adapter = _port_adapter(domain, suite.port)
            return adapter.capabilities, type(adapter).__name__
    except KeyError as e:
        # An adapter with no default for a key, such as the redis URI, reads
        # it straight from the configuration.
        print(
            f"Error initializing {suite.port} adapter '{suite.adapter}': "
            f"the configuration has no {e} key. Set it with --uri or --config."
        )
        raise typer.Exit(code=1) from e
    except Exception as e:  # any setup error exits 1 with the message
        print(f"Error initializing {suite.port} adapter '{suite.adapter}': {e}")
        raise typer.Exit(code=1) from e
    finally:
        # Leaving the domain context does not close the adapters, and the
        # pytest runs each open their own.
        domain.close()


def _plan_port_rows(
    flag_class: type[Flag], declared: Flag, requested: list[Flag] | None
) -> tuple[list[str], list[str]]:
    """Return the rows to run and the flag rows to skip as not declared.

    Without ``requested``, the rows are ``unmarked`` and then each single flag
    of ``flag_class``. With it, the rows are the requested flags only.
    """
    flags = requested if requested is not None else list(flag_class)
    rows_to_run = [] if requested is not None else [UNMARKED_ROW]
    rows_to_skip: list[str] = []
    for flag in flags:
        (rows_to_run if flag in declared else rows_to_skip).append(str(flag.name))
    return rows_to_run, rows_to_skip


def _port_row_command(suite: PortSuite, row: str, verbose: bool) -> list[str]:
    """Build the pytest command that runs one row of a port's suite."""
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(suite.suite_dir),
        "--port",
        suite.port,
        "--adapter",
        suite.adapter,
        "--adapter-config",
        json.dumps(suite.adapter_config),
        "--capability",
        "none" if row == UNMARKED_ROW else row,
        "--cache-clear",
        "--no-header",
    ]
    cmd.extend(["-v"] if verbose else ["--tb=no", "-q"])
    return cmd


def _is_legacy_test_dir(suite: PortSuite) -> bool:
    """Return whether ``suite`` runs a ``--test-dir`` folder outside ``tests/conformance``.

    Such a folder takes the pytest options of the old database suite, which
    the ``adapter_conformance`` plugin registers. Remove in 0.21.0, with the
    deprecation ``test_adapter_test_dir``.
    """
    return not suite.suite_dir.resolve().is_relative_to(CONFORMANCE_DIR.resolve())


def _suite_rows(suite: PortSuite, flag_rows: list[str]) -> list[str]:
    """Return ``flag_rows``, or for a legacy ``--test-dir`` the markers that stand for them."""
    if not _is_legacy_test_dir(suite):
        return flag_rows
    return [
        marker
        for marker, flags in _DEPRECATED_DATABASE_MARKER_FLAGS.items()
        if set(flags) & set(flag_rows)
    ]


def _legacy_row_command(suite: PortSuite, marker: str, verbose: bool) -> list[str]:
    """Build the pytest command that runs one marker of a legacy ``--test-dir``."""
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(suite.suite_dir),
        "-m",
        marker,
        f"--db={suite.adapter.upper()}",
        "--cache-clear",
        "--no-header",
    ]
    cmd.extend(["-v"] if verbose else ["--tb=no", "-q"])
    return cmd


def _run_port_rows(
    suite: PortSuite, rows: list[str], verbose: bool
) -> list[CapabilityResult]:
    """Run pytest once per row of a port's suite and collect the results."""
    build = _legacy_row_command if _is_legacy_test_dir(suite) else _port_row_command
    results: list[CapabilityResult] = []
    for row in rows:
        if verbose:
            print(f"Testing capability: {row}...")
        results.append(_run_capability_command(row, build(suite, row, verbose)))
    return results
