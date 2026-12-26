"""Tests that generate a project with `protean new` and start it.

The template tests in `test_new_template.py` match the text of the generated
`domain.toml` with regexes. These tests load the file and start the domain. They
start only the choices whose adapters need no live service. For the other choices,
`TestScaffoldedKeysMatchWhatAdaptersRead` compares the scaffolded keys with the
keys each adapter reads.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.cli.dx import app as dx_app
from tests.shared import POSTGRES_URI
from tests.support.migrations import fresh_database, table_names
from tests.support.project_tests import passed_count, project_env, run_tests_in

# Each test generates and starts its own project. The autouse domain fixture would
# build an unrelated Domain per test.
pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

# Real test files that the tests below copy into a generated project and run.
_CHECKS = Path(__file__).parent / "project_checks"

# Choices whose provider can start with nothing else running.
OFFLINE_CHOICES: list[tuple[str, list[str]]] = [
    ("defaults", []),
    ("memory database", ["-d", "database=memory"]),
    ("sqlite database", ["-d", "database=sqlite"]),
    ("redis broker", ["-d", "broker=redis"]),
    ("redis-pubsub broker", ["-d", "broker=redis-pubsub"]),
    ("redis cache", ["-d", "cache=redis"]),
]

_INIT = (
    "import sys; sys.path.insert(0, 'src')\n"
    "from {pkg}.domain import {pkg} as domain\n"
    "domain.init()\n"
    "print('initialised')\n"
)

_INIT_REVERSED = (
    "import os; _listdir = os.listdir; "
    "os.listdir = lambda *args, **kwargs: list(reversed(_listdir(*args, **kwargs)))\n"
    "import sys; sys.path.insert(0, 'src')\n"
    "from {pkg}.domain import {pkg} as domain\n"
    "domain.init()\n"
    "print('initialised')\n"
)


def _generate(tmp_path: Path, extra: list[str], name: str = "scaffolded") -> Path:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    result = CliRunner().invoke(
        app,
        ["new", name, "-o", str(out), "--defaults", "--skip-setup", *extra],
    )
    assert result.exit_code == 0, f"protean new failed: {result.output}"
    return out / name


class TestGeneratedProjectStarts:
    @pytest.mark.parametrize(
        ("label", "extra"), OFFLINE_CHOICES, ids=[c[0] for c in OFFLINE_CHOICES]
    )
    def test_domain_initialises(self, tmp_path, label, extra):
        project = _generate(tmp_path, extra)

        completed = subprocess.run(
            [sys.executable, "-c", _INIT.format(pkg="scaffolded")],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
        )

        assert completed.returncode == 0, (
            f"`protean new` with {label} generates a project whose domain does "
            f"not initialise:\n{completed.stderr}"
        )
        assert "initialised" in completed.stdout

    def test_domain_initialises_with_reverse_discovery_order(self, tmp_path):
        project = _generate(tmp_path, [])

        completed = subprocess.run(
            [sys.executable, "-c", _INIT_REVERSED.format(pkg="scaffolded")],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
        )

        assert completed.returncode == 0, (
            "The generated domain must initialise when module discovery order "
            f"is reversed:\n{completed.stderr}"
        )
        assert "initialised" in completed.stdout

    @pytest.mark.parametrize(
        ("label", "extra"),
        [
            ("memory database", []),
            ("sqlite database", ["-d", "database=sqlite"]),
        ],
        # The repo's conftest skips an item that has a bare provider name such as
        # "sqlite" in its keywords. Only the provider's flag turns that skip off.
        # The generated sqlite project needs no live service, so the ids avoid
        # those names.
        ids=["memory database", "sqlite database"],
    )
    def test_generated_test_suite_runs_and_passes(self, tmp_path, label, extra):
        """The generated suite passes on the in-memory provider and on sqlite.

        The scaffold ships a write-path test and a read-path test for the example
        slice, and both must pass. The in-memory provider creates tables on
        demand. On sqlite, the read-path test persists an aggregate and its
        projection, so it fails with "no such table" when the scaffold never
        creates its schema.
        """
        project = _generate(tmp_path, extra)

        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:randomly", "-q", "tests"],
            cwd=project,
            env=project_env(project),
            capture_output=True,
            text=True,
            check=False,
        )

        assert completed.returncode == 0, (
            f"The generated project's own test suite ({label}) does not pass:\n"
            f"{completed.stdout}\n{completed.stderr}"
        )

        match = re.search(r"(\d+) passed", completed.stdout)
        assert match, f"no pass count in pytest output:\n{completed.stdout}"
        assert int(match.group(1)) >= 2, (
            "The scaffold must ship at least two passing tests so a fresh "
            f"project is not green on nothing:\n{completed.stdout}"
        )

    @pytest.mark.postgresql
    def test_generated_suite_runs_and_passes_on_postgresql(self, tmp_path):
        """The example's columns hold the project's identities on PostgreSQL."""
        project = _generate(tmp_path, ["-d", "database=postgresql"])

        with fresh_database(POSTGRES_URI) as url:
            completed = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "no:randomly", "-q", "tests"],
                cwd=project,
                env={**project_env(project), "DATABASE_URL": url},
                capture_output=True,
                text=True,
                check=False,
            )

        assert completed.returncode == 0, f"{completed.stdout}\n{completed.stderr}"
        assert passed_count(completed) >= 2, completed.stdout

    def test_generated_suite_passes_without_the_example(self, tmp_path):
        project = _generate(tmp_path, ["-d", "include_example=false"])

        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:randomly", "-q", "tests"],
            cwd=project,
            env=project_env(project),
            capture_output=True,
            text=True,
            check=False,
        )

        assert completed.returncode == 0, (
            "An opt-out project's own test suite does not pass:\n"
            f"{completed.stdout}\n{completed.stderr}"
        )

        match = re.search(r"(\d+) passed", completed.stdout)
        assert match, f"no pass count in pytest output:\n{completed.stdout}"
        # The scaffold generates a smoke test even with `include_example=false`.
        assert int(match.group(1)) >= 1, (
            "An opt-out project must still ship at least one passing test so "
            f"`pytest` does not exit 5 on nothing:\n{completed.stdout}"
        )

    @pytest.mark.parametrize(
        ("label", "extra"),
        [
            ("memory database", []),
            ("sqlite database", ["-d", "database=sqlite"]),
        ],
        # The ids avoid bare provider names, as in
        # test_generated_test_suite_runs_and_passes.
        ids=["memory database", "sqlite database"],
    )
    def test_generated_tests_do_not_see_each_others_data(self, tmp_path, label, extra):
        """The generated conftest clears each test's data before the next test runs.

        In `test_isolation.py`, the first test persists an aggregate. The second
        runs after it in file order and requires an empty repository. The pair
        passes only if the generated conftest resets the stores after every test.
        The third test requires exactly one domain context on the stack, so a
        session-wide context under the per-test one fails it.
        """
        project = _generate(tmp_path, extra)

        completed = run_tests_in(
            project, [_CHECKS / "test_isolation.py"], "tests/scaffolded/application"
        )

        assert completed.returncode == 0, (
            f"Generated tests ({label}) leak data into each other:\n"
            f"{completed.stdout}\n{completed.stderr}"
        )
        assert passed_count(completed) == 3, completed.stdout

    def test_generated_suite_drops_the_schema_at_session_end(self, tmp_path):
        project = _generate(tmp_path, ["-d", "database=sqlite"])
        db_file = project / "scaffolded.db"

        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:randomly", "-q", "tests"],
            cwd=project,
            env=project_env(project),
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, f"{completed.stdout}\n{completed.stderr}"
        # The example tests write to the tables, so a run that passed them
        # had tables while it ran.
        assert re.search(r"\b[1-9]\d* passed\b", completed.stdout), completed.stdout

        assert db_file.exists(), "the suite did not use the scaffold's sqlite file"
        with sqlite3.connect(db_file) as conn:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            ]
        assert tables == [], f"tables left after the session: {tables}"

    def test_generated_conftest_uses_domain_fixture(self, tmp_path):
        project = _generate(tmp_path, [])
        tests_dir = project / "tests" / "scaffolded"
        conftest = (tests_dir / "conftest.py").read_text(encoding="utf-8")

        assert "from protean.integrations.pytest import DomainFixture" in conftest
        for leftover in ("load_config(", "run_around_tests", "_data_reset("):
            assert leftover not in conftest, (
                f"the generated conftest still carries {leftover!r}"
            )

        example_tests = (tests_dir / "application" / "test_example.py").read_text(
            encoding="utf-8"
        )
        assert "bootstrap_domain" not in example_tests

    def test_example_package_init_has_no_submodule_imports(self, tmp_path):
        project = _generate(tmp_path, [])
        init = project / "src" / "scaffolded" / "example" / "__init__.py"

        assert init.exists(), "the example package initializer was not generated"
        offending = [
            line
            for line in init.read_text().splitlines()
            if re.match(r"\s*from\s+\.", line)
            or re.match(r"\s*import\s+scaffolded\.example\.\w", line)
            or re.match(r"\s*from\s+scaffolded\.example\b", line)
        ]
        assert not offending, (
            "the example `__init__.py` must not import from submodules; a "
            f"relative import during traversal risks a cycle: {offending}"
        )

    def test_generated_project_passes_check(self, tmp_path):
        project = _generate(tmp_path, [])

        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "protean",
                "check",
                "-d",
                "src/scaffolded/domain.py:scaffolded",
            ],
            cwd=project,
            env=project_env(project),
            capture_output=True,
            text=True,
            check=False,
        )

        assert completed.returncode == 0, (
            "`protean check` must pass on a freshly generated project:\n"
            f"{completed.stdout}\n{completed.stderr}"
        )


class TestGeneratedSharedValueObjects:
    def test_shared_value_objects_enforce_their_rules(self, tmp_path):
        """The value objects reject a bad email and do exact money sums in one currency."""
        project = _generate(tmp_path, [])

        result = run_tests_in(
            project, [_CHECKS / "test_shared_value_objects.py"], "tests/scaffolded"
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert passed_count(result) == 7, result.stdout


class TestGeneratedCodeUsesTheClassForm:
    """The example and shared modules declare each class on a base from ``protean``.

    The modules sit in the domain's folder, so they import no domain object.
    """

    def _element_modules(self, project: Path) -> dict[str, str]:
        package = project / "src" / "scaffolded"
        return {
            path.relative_to(package).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(package.rglob("*.py"))
            if path.name not in {"domain.py", "__init__.py"}
        }

    def test_modules_carry_no_decorator_and_no_legacy_base(self, tmp_path):
        modules = self._element_modules(_generate(tmp_path, []))

        assert "example/aggregate.py" in modules
        assert "shared/value_objects.py" in modules
        for path, text in modules.items():
            assert not re.search(r"^\s*@scaffolded\.", text, re.MULTILINE), path
            assert not re.search(
                r"\bBase(Aggregate|Command|Event|Projection|ValueObject)\b", text
            ), path

    def test_modules_import_no_domain(self, tmp_path):
        modules = self._element_modules(_generate(tmp_path, []))

        assert "example/command_handlers.py" in modules
        for path, text in modules.items():
            assert not re.search(r"^from \S*domain import", text, re.MULTILINE), path

    @pytest.mark.parametrize(
        ("path", "statement"),
        [
            ("example/aggregate.py", "class Example(Aggregate):"),
            (
                "example/commands.py",
                'class CreateExample(Command, part_of="Example"):',
            ),
            ("example/projection.py", "class ExampleSummary(Projection):"),
            ("shared/value_objects.py", "class Money(ValueObject):"),
        ],
    )
    def test_class_statement_names_its_base(self, tmp_path, path, statement):
        modules = self._element_modules(_generate(tmp_path, []))

        assert statement in modules[path]

    def test_fields_are_written_in_the_field_form(self, tmp_path):
        modules = self._element_modules(_generate(tmp_path, []))
        line = "description: str | None = field(max_length=500, default=None)"

        for path in [
            "example/aggregate.py",
            "example/commands.py",
            "example/events.py",
            "example/projection.py",
        ]:
            assert line in modules[path], path
        for path, text in modules.items():
            assert not re.search(r"\b(String|Identifier|Auto|DateTime)\(", text), path
            assert "required=True" not in text, path

    def test_protean_upgrade_finds_nothing_to_rewrite(self, tmp_path):
        project = _generate(tmp_path, [])
        before = self._element_modules(project)

        completed = _run_protean(project, "upgrade", "src", "--check")

        assert completed.returncode == 0, completed.stdout + completed.stderr
        assert completed.stdout == "No old forms found.\n"
        assert self._element_modules(project) == before


class TestGeneratedExampleIdentity:
    def test_example_slice_shares_one_identity_type(self, tmp_path):
        """The aggregate, its event and its projection declare ``ExampleId``."""
        project = _generate(tmp_path, [])

        result = run_tests_in(
            project, [_CHECKS / "test_example_identity.py"], "tests/scaffolded"
        )

        assert result.returncode == 0, result.stdout + result.stderr
        assert passed_count(result) == 4, result.stdout


class TestCommandsFindTheGeneratedDomain:
    @pytest.mark.parametrize(
        "command",
        [["db", "setup"], ["server", "--test-mode"]],
        ids=["db setup", "server test mode"],
    )
    def test_command_runs_without_a_domain_option(self, tmp_path, command):
        project = _generate(tmp_path, ["-d", "database=sqlite"])

        # With no `--domain` and no `src` on `PYTHONPATH`, discovery finds the
        # domain under `src/` and puts `src` on the import path itself.
        completed = _run_protean(project, *command)

        assert completed.returncode == 0, (
            f"`protean {' '.join(command)}` with no --domain fails in a "
            f"generated project:\n{completed.stdout}\n{completed.stderr}"
        )


def _env_without_src(project: Path) -> dict[str, str]:
    """Return `project_env` without `src/` on `PYTHONPATH` and without `PROTEAN_DOMAIN`.

    A command then finds the domain through discovery alone, as it does from the
    project root. A `PROTEAN_DOMAIN` exported in the parent shell would point it
    elsewhere.
    """
    env = project_env(project)
    env["PYTHONPATH"] = os.pathsep.join(
        entry
        for entry in env["PYTHONPATH"].split(os.pathsep)
        if entry != str(project / "src")
    )
    env.pop("PROTEAN_DOMAIN", None)
    return env


def _run_protean(
    project: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """*env* adds variables over `_env_without_src`."""
    return subprocess.run(
        [sys.executable, "-m", "protean", *args],
        cwd=project,
        env={**_env_without_src(project), **(env or {})},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


_MIGRATION_PATHS = [
    "migrations/alembic.ini",
    "migrations/env.py",
    "migrations/script.py.mako",
    "migrations/versions/",
]


class TestSqlProjectGetsMigrations:
    def test_folder_is_written_with_no_migration(self, tmp_path):
        project = _generate(tmp_path, ["-d", "database=sqlite"])
        migrations = project / "migrations"

        for name in ("alembic.ini", "env.py", "script.py.mako"):
            assert (migrations / name).is_file(), f"migrations/{name} is missing"
        assert (migrations / "versions").is_dir()
        assert list((migrations / "versions").iterdir()) == []

    def test_folder_equals_what_db_init_writes(self, tmp_path):
        scaffolded = _generate(tmp_path / "scaffolded", ["-d", "database=sqlite"])
        initialised = _generate(tmp_path / "initialised", ["-d", "database=sqlite"])
        shutil.rmtree(initialised / "migrations")

        completed = _run_protean(initialised, "db", "init")
        assert completed.returncode == 0, completed.stdout + completed.stderr

        for name in ("alembic.ini", "env.py", "script.py.mako"):
            assert (scaffolded / "migrations" / name).read_bytes() == (
                initialised / "migrations" / name
            ).read_bytes(), f"migrations/{name} differs from `protean db init`"
        assert list((scaffolded / "migrations" / "versions").iterdir()) == []
        assert list((initialised / "migrations" / "versions").iterdir()) == []

    def test_dry_run_lists_the_migrations_folder(self, tmp_path):
        out = tmp_path / "out"
        out.mkdir()
        result = CliRunner().invoke(
            app,
            [
                "new",
                "scaffolded",
                "-o",
                str(out),
                "-d",
                "database=sqlite",
                "--defaults",
                "--skip-setup",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0, result.output

        listed = result.output.splitlines()
        for path in _MIGRATION_PATHS:
            assert path in listed, f"--dry-run does not list {path}"
        assert not (out / "scaffolded").exists()

    def test_dry_run_lists_the_same_paths_an_apply_creates(self, tmp_path):
        from protean.scaffold import create_project

        dry_out = tmp_path / "dry"
        dry_out.mkdir()
        listed = create_project(
            "scaffolded",
            output_folder=str(dry_out),
            data={"database": "sqlite"},
            dry_run=True,
            defaults=True,
        )
        apply_out = tmp_path / "apply"
        apply_out.mkdir()
        created = create_project(
            "scaffolded",
            output_folder=str(apply_out),
            data={"database": "sqlite"},
            defaults=True,
        )

        assert set(_MIGRATION_PATHS) <= set(listed)
        assert set(listed) == set(created)

    def test_default_project_gets_no_migrations_folder(self, tmp_path):
        """`--defaults` with no `database` answer resolves to memory."""
        project = _generate(tmp_path, [])
        assert (project / "src").is_dir()
        assert not (project / "migrations").exists()

    def test_migrate_upgrade_and_check_run_from_the_project_root(self, tmp_path):
        project = _generate(tmp_path, ["-d", "database=sqlite"])

        for command in (
            ["db", "migrate", "-m", "initial"],
            ["db", "upgrade"],
            ["db", "check"],
        ):
            completed = _run_protean(project, *command)
            assert completed.returncode == 0, (
                f"`protean {' '.join(command)}` fails in a generated SQLite "
                f"project:\n{completed.stdout}\n{completed.stderr}"
            )

        revisions = list((project / "migrations" / "versions").glob("*.py"))
        assert len(revisions) == 1, revisions
        assert "op.create_table" in revisions[0].read_text(encoding="utf-8")


@contextlib.contextmanager
def _sql_event_store_project(
    tmp_path: Path, database: str
) -> Iterator[tuple[Path, str, dict[str, str]]]:
    """Generate an `event_store=sql` project on *database*.

    Yields the project, its database URL and the environment a command needs to
    reach that database. The SQLite project keeps the file its `domain.toml`
    names. The PostgreSQL project gets a fresh database on the test server,
    dropped afterwards, so the run leaves the shared server as it found it.
    """
    project = _generate(
        tmp_path, ["-d", f"database={database}", "-d", "event_store=sql"]
    )
    if database == "sqlite":
        yield project, f"sqlite:///{project / 'scaffolded.db'}", {}
    else:
        with fresh_database(POSTGRES_URI) as url:
            yield project, url, {"DATABASE_URL": url}


_SQL_EVENT_STORE_DATABASES = [
    pytest.param("sqlite", id="sqlite database"),
    pytest.param("postgresql", id="postgresql database", marks=pytest.mark.postgresql),
]


@pytest.mark.parametrize("database", _SQL_EVENT_STORE_DATABASES)
class TestSqlEventStoreProject:
    """A project generated with `event_store=sql` keeps its events in its own database."""

    def test_domain_initialises(self, tmp_path, database):
        with _sql_event_store_project(tmp_path, database) as (project, _, env):
            completed = subprocess.run(
                [sys.executable, "-c", _INIT.format(pkg="scaffolded")],
                cwd=project,
                env={**project_env(project), **env},
                capture_output=True,
                text=True,
                check=False,
            )

        assert completed.returncode == 0, completed.stderr
        assert "initialised" in completed.stdout

    def test_db_setup_creates_the_event_store_tables(self, tmp_path, database):
        with _sql_event_store_project(tmp_path, database) as (project, url, env):
            completed = _run_protean(project, "db", "setup", env=env)
            assert completed.returncode == 0, completed.stdout + completed.stderr
            tables = table_names(url)

        assert {"messages", "snapshots", "example"} <= tables

    def test_events_are_stored_in_the_project_database(self, tmp_path, database):
        with _sql_event_store_project(tmp_path, database) as (project, _, env):
            # The aggregate lives in the project's package, where the domain finds
            # it on ``init()``.
            account_dir = project / "src" / "scaffolded" / "account"
            account_dir.mkdir()
            (account_dir / "__init__.py").write_text("")
            shutil.copy(_CHECKS / "account.py", account_dir / "account.py")
            completed = run_tests_in(
                project,
                [_CHECKS / "test_sql_event_store.py"],
                "tests/scaffolded/application",
                env=env,
            )

        assert completed.returncode == 0, f"{completed.stdout}\n{completed.stderr}"
        assert passed_count(completed) == 2, completed.stdout


class TestGeneratedProjectIsDxManaged:
    def test_agents_md_is_written_and_non_empty(self, tmp_path):
        project = _generate(tmp_path, [])
        agents = project / "AGENTS.md"
        assert agents.exists(), "protean new must write AGENTS.md at the project root"
        assert agents.read_text(encoding="utf-8").strip(), "AGENTS.md is empty"

    def test_agents_md_equals_a_dx_install(self, tmp_path):
        project = _generate(tmp_path, [])

        installed_dir = tmp_path / "dx-installed"
        installed_dir.mkdir()
        result = CliRunner().invoke(dx_app, ["install", "-p", str(installed_dir)])
        assert result.exit_code == 0, result.output

        scaffolded = (project / "AGENTS.md").read_text(encoding="utf-8")
        from_install = (installed_dir / "AGENTS.md").read_text(encoding="utf-8")
        # The scaffold and `dx install` use the same dx renderers at the same pack
        # version.
        assert scaffolded == from_install
        # The markers tell the managed-block form apart from the bare
        # `docs generate --type=agents` output.
        assert "<!-- PROTEAN:BEGIN protean -->" in scaffolded
        assert "# Protean agent guidance" in scaffolded

    def test_ships_the_claude_bridge_and_dx_state(self, tmp_path):
        project = _generate(tmp_path, [])

        claude = project / "CLAUDE.md"
        assert claude.read_text(encoding="utf-8") == (
            "<!-- PROTEAN:BEGIN protean -->\n@AGENTS.md\n<!-- PROTEAN:END protean -->\n"
        )

        state_file = project / ".protean" / "dx-state.json"
        assert state_file.exists(), "protean new must write the dx state file"
        entries = json.loads(state_file.read_text(encoding="utf-8"))["entries"]
        assert set(entries) == {"AGENTS.md", "CLAUDE.md"}

    def test_ships_only_the_baseline_not_the_optional_files(self, tmp_path):
        project = _generate(tmp_path, [])
        for rel in (
            ".mcp.json",
            ".cursor/rules/protean.mdc",
            ".github/copilot-instructions.md",
            "opencode.json",
        ):
            assert not (project / rel).exists(), (
                f"protean new must not write the optional dx file {rel}"
            )

    def test_dx_check_passes_on_a_fresh_project(self, tmp_path):
        project = _generate(tmp_path, [])
        result = CliRunner().invoke(dx_app, ["check", "-p", str(project)])
        assert result.exit_code == 0, result.output
        assert "Up to date" in result.output

    def test_dry_run_writes_no_baseline_files(self, tmp_path):
        out = tmp_path / "out"
        out.mkdir(parents=True, exist_ok=True)
        result = CliRunner().invoke(
            app,
            [
                "new",
                "scaffolded",
                "-o",
                str(out),
                "--defaults",
                "--skip-setup",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0, f"protean new --dry-run failed: {result.output}"
        project = out / "scaffolded"
        assert not (project / "AGENTS.md").exists()
        assert not (project / "CLAUDE.md").exists()
        assert not (project / ".protean" / "dx-state.json").exists()

    def test_dry_run_lists_the_same_files_an_apply_creates(self, tmp_path):
        from protean.scaffold import create_project

        dry_out = tmp_path / "dry"
        dry_out.mkdir(parents=True, exist_ok=True)
        listed = create_project(
            "scaffolded", output_folder=str(dry_out), dry_run=True, defaults=True
        )

        apply_out = tmp_path / "apply"
        apply_out.mkdir(parents=True, exist_ok=True)
        created = create_project(
            "scaffolded", output_folder=str(apply_out), defaults=True
        )

        # A dry run renders through the same code path into a temp dir. Comparing
        # whole sets catches an extra file, a missing file or a different
        # relative-path form.
        assert set(listed) == set(created)
        assert {"AGENTS.md", "CLAUDE.md", ".protean/dx-state.json"} <= set(listed)
        assert not (dry_out / "scaffolded").exists()


class TestGeneratedConfigIsValidToml:
    @pytest.mark.parametrize(
        ("label", "extra"), OFFLINE_CHOICES, ids=[c[0] for c in OFFLINE_CHOICES]
    )
    def test_domain_toml_parses(self, tmp_path, label, extra):
        # Substitution runs over parsed strings, so `${VAR|default}` must be quoted.
        project = _generate(tmp_path, extra)
        config = project / "src" / "scaffolded" / "domain.toml"

        with config.open("rb") as handle:
            tomllib.load(handle)  # Raises TOMLDecodeError on invalid TOML.

    def test_every_env_substitution_is_quoted(self, tmp_path):
        # A direct check of the unquoted form gives a message that names the cause.
        project = _generate(tmp_path, [])
        text = (project / "src" / "scaffolded" / "domain.toml").read_text()

        unquoted = [
            line
            for line in text.splitlines()
            if "${" in line
            and not line.lstrip().startswith("#")
            # A quoted value has a quote between `=` and `${`.
            and not any(q in line.split("${", 1)[0].split("=", 1)[-1] for q in "\"'")
        ]
        assert not unquoted, (
            "Environment substitutions must sit inside a TOML string; these do "
            f"not, so the file will not parse: {unquoted}"
        )


class TestScaffoldedKeysMatchWhatAdaptersRead:
    def test_redis_sections_use_the_key_the_adapter_reads(self, tmp_path):
        project = _generate(tmp_path, ["-d", "broker=redis", "-d", "cache=redis"])
        text = (project / "src" / "scaffolded" / "domain.toml").read_text()

        assert "redis_url" not in text, (
            "The Redis broker and cache read `conn_info['URI']`; `redis_url` is "
            "silently ignored."
        )
        assert 'URI = "${REDIS_URL' in text

    def test_no_stray_database_key(self, tmp_path):
        """SQLAlchemy forwards unknown `[databases.*]` keys to create_engine()."""
        project = _generate(tmp_path, ["-d", "database=sqlite"])
        config = project / "src" / "scaffolded" / "domain.toml"

        with config.open("rb") as handle:
            parsed = tomllib.load(handle)

        for name, section in parsed.get("databases", {}).items():
            assert "database" not in section, (
                f"[databases.{name}] carries a `database` key, which SQLAlchemy "
                "rejects with TypeError when it reaches create_engine()."
            )

    def test_every_database_provider_is_registered(self, tmp_path):
        """`sqlalchemy` is the library, not a provider name."""
        from importlib.metadata import entry_points

        # `.select(group=...)` is how the provider registry discovers plugins.
        registered = {
            ep.name for ep in entry_points().select(group="protean.databases")
        }
        assert registered, "no provider entry points found"

        project = _generate(tmp_path, [])
        config = project / "src" / "scaffolded" / "domain.toml"
        with config.open("rb") as handle:
            parsed = tomllib.load(handle)

        for name, section in parsed.get("databases", {}).items():
            provider = section.get("provider")
            assert provider in registered, (
                f"[databases.{name}] names provider {provider!r}, which is not "
                f"registered. Known: {sorted(registered)}"
            )

    def test_no_orphaned_logging_toml(self, tmp_path):
        project = _generate(tmp_path, [])

        assert not (project / "logging.toml").exists(), (
            "logging.toml is generated but nothing reads it; [logging] in "
            "domain.toml is the only config Domain.configure_logging loads."
        )

    def test_commented_logging_keys_are_all_read_by_the_framework(self, tmp_path):
        # Union across every site that reads `domain.toml`'s `[logging]` table.
        known_logging_keys = {
            # Domain.configure_logging (src/protean/domain/__init__.py)
            "level",
            "format",
            "log_dir",
            "log_file_prefix",
            "max_bytes",
            "backup_count",
            "redact",
            "per_logger",
            # src/protean/utils/logging.py
            "slow_handler_threshold_ms",
            # SQLAlchemy adapter (get_logging_config_value)
            "slow_query_threshold_ms",
            "slow_query_truncate_chars",
        }

        project = _generate(tmp_path, [])
        text = (project / "src" / "scaffolded" / "domain.toml").read_text()

        match = re.search(
            r"^# \[logging\]\n(.*?)(?=\n\n|\Z)", text, re.MULTILINE | re.DOTALL
        )
        assert match, "domain.toml no longer ships a commented [logging] block"

        parsed_keys = set()
        for line in match.group(1).splitlines():
            if line.strip().startswith("# ["):
                # The `[logging.per_logger]` subtable holds logger names, which
                # are not [logging] keys.
                break
            if line.strip() == "#":
                continue
            key_match = re.match(r"# (\w+) = ", line)
            if key_match:
                parsed_keys.add(key_match.group(1))

        assert parsed_keys, "no keys parsed out of the commented [logging] block"
        assert parsed_keys <= known_logging_keys, (
            f"domain.toml's commented [logging] block names keys nothing "
            f"reads: {parsed_keys - known_logging_keys}"
        )
