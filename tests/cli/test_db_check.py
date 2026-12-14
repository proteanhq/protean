"""Tests for ``protean db check`` on SQLite.

The aggregate ``Order`` has the table ``order``, a reserved word, so each
statement and each line of output has to handle a quoted name.
"""

import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy

from protean.adapters.database.memory import MemoryDatabase
from protean.port.database import DatabaseCapabilities
from tests.support.migrations import (
    MigrationsProject,
    block_alembic,
    make_project,
    no_change_model,
    raw_index_model,
)

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

MODELS = Path(__file__).parent / "migration_models"

MATCHES = "The database matches the table definitions."


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path}"


@pytest.fixture
def database(tmp_path) -> Path:
    return tmp_path / "shop.db"


@pytest.fixture
def project(tmp_path, monkeypatch, database) -> Iterator[MigrationsProject]:
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": {"provider": "sqlite", "database_uri": sqlite_url(database)}},
    )

    yield project

    project.forget_modules()


def start_at_head(project: MigrationsProject, model: Path | str) -> None:
    """Bring the database to head for a model file or a model fragment."""
    if isinstance(model, Path):
        project.copy_model(model)
    else:
        project.write(model)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")


def execute(database: Path, statement: str) -> None:
    engine = sqlalchemy.create_engine(sqlite_url(database))
    try:
        with engine.begin() as connection:
            connection.execute(sqlalchemy.text(statement))
    finally:
        engine.dispose()


def schema_state(
    database: Path,
) -> tuple[list[str], dict[str, list[tuple[str, str, bool]]], list[str]]:
    """Return the ``alembic_version`` rows, the columns of every table and the indexes.

    A column is its name, type and nullability. SQLAlchemy skips expression
    indexes when it reflects a SQLite table, so the indexes come from
    ``sqlite_master``.
    """
    engine = sqlalchemy.create_engine(sqlite_url(database))
    try:
        with engine.connect() as connection:
            inspector = sqlalchemy.inspect(connection)
            tables = {
                table: [
                    (column["name"], str(column["type"]), column["nullable"])
                    for column in inspector.get_columns(table)
                ]
                for table in inspector.get_table_names()
            }
            versions = (
                [
                    row[0]
                    for row in connection.execute(
                        sqlalchemy.text("SELECT version_num FROM alembic_version")
                    )
                ]
                if "alembic_version" in tables
                else []
            )
            indexes = sorted(
                row[0]
                for row in connection.execute(
                    sqlalchemy.text(
                        "SELECT name FROM sqlite_master WHERE type = 'index'"
                    )
                )
            )
    finally:
        engine.dispose()
    return versions, tables, indexes


def revision_id(path: Path) -> str:
    found = re.search(
        r"^revision: str = '(\w+)'$", path.read_text("utf-8"), re.MULTILINE
    )
    assert found is not None
    return found.group(1)


def one_line(text: str) -> str:
    return " ".join(text.split())


class TestCheckReportsAgreement:
    def test_an_unchanged_model_exits_0(self, project):
        start_at_head(project, MODELS / "order.py")

        result = project.run("check")

        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == MATCHES
        assert result.stderr == ""

    def test_a_table_the_domain_does_not_declare_is_ignored(self, project, database):
        start_at_head(project, MODELS / "order.py")
        execute(database, "CREATE TABLE legacy (id INTEGER PRIMARY KEY, code TEXT)")

        result = project.run("check")

        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == MATCHES

    @pytest.mark.parametrize(
        "model", [no_change_model("sqlite"), raw_index_model("sqlite")]
    )
    # SQLAlchemy warns that it skips an expression index when it reflects a
    # SQLite table; ``check`` hides that warning as ``migrate`` does.
    @pytest.mark.filterwarnings(
        "error:Skipped unsupported reflection:sqlalchemy.exc.SAWarning"
    )
    def test_declared_and_raw_indexes_report_no_difference(self, project, model):
        start_at_head(project, model)

        result = project.run("check")

        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == MATCHES
        assert result.stderr == ""

    def test_a_second_provider_through_directory(self, project, tmp_path):
        shop = tmp_path / "shop-orders.db"
        project.databases = {
            "default": {"provider": "memory"},
            "shop": {"provider": "sqlite", "database_uri": sqlite_url(shop)},
        }
        project.copy_model(MODELS / "shop_order.py")
        project.run_ok("init", "--provider", "shop", "--directory", "migrations/shop")
        project.run_ok("migrate", "-m", "initial", "--directory", "migrations/shop")
        project.run_ok("upgrade", "--directory", "migrations/shop")

        result = project.run("check", "--directory", "migrations/shop")

        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == MATCHES
        _, tables, _ = schema_state(shop)
        assert "order" in tables


class TestCheckReportsDifferences:
    def test_a_field_without_a_migration(self, project):
        start_at_head(project, MODELS / "order.py")
        project.copy_model(MODELS / "order_with_discount.py")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["add_column order.discount"]
        assert result.stderr == ""

    def test_a_column_added_by_hand(self, project, database):
        start_at_head(project, MODELS / "order.py")
        execute(database, 'ALTER TABLE "order" ADD COLUMN extra VARCHAR(10)')

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["remove_column order.extra"]

    def test_a_longer_column(self, project):
        start_at_head(project, MODELS / "order.py")
        project.copy_model(MODELS / "order_with_longer_name.py")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["modify_type order.name"]

    def test_a_raw_index_the_table_lacks(self, project):
        start_at_head(project, MODELS / "order.py")
        project.copy_model(MODELS / "order_with_raw_index.py")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["add_index order.ix_order_raw"]

    def test_a_table_without_a_migration(self, project):
        start_at_head(project, MODELS / "order.py")
        project.copy_model(MODELS / "order_and_product.py")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["add_table product"]

    def test_the_lines_are_sorted(self, project, database):
        # ``compare_metadata`` reports the column before the raw index is
        # added, so only the sort puts ``add_index`` first.
        start_at_head(project, MODELS / "order.py")
        execute(database, 'ALTER TABLE "order" ADD COLUMN extra VARCHAR(10)')
        project.copy_model(MODELS / "order_with_raw_index.py")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == [
            "add_index order.ix_order_raw",
            "remove_column order.extra",
        ]

    def test_an_unnamed_constraint_names_its_columns(self, project):
        start_at_head(project, MODELS / "order_with_status.py")
        project.copy_model(MODELS / "order_with_unique_fields.py")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == [
            "add_constraint order.name",
            "add_constraint order.status",
        ]

    def test_a_field_without_a_migration_for_a_second_provider(self, project, tmp_path):
        shop = tmp_path / "shop-orders.db"
        project.databases = {
            "default": {"provider": "memory"},
            "shop": {"provider": "sqlite", "database_uri": sqlite_url(shop)},
        }
        project.copy_model(MODELS / "shop_order.py")
        project.run_ok("init", "--provider", "shop", "--directory", "migrations/shop")
        project.run_ok("migrate", "-m", "initial", "--directory", "migrations/shop")
        project.run_ok("upgrade", "--directory", "migrations/shop")
        project.copy_model(MODELS / "shop_order_with_discount.py")

        result = project.run("check", "--directory", "migrations/shop")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["add_column order.discount"]


class TestCheckWritesNothing:
    def test_the_version_columns_and_folder_stay(self, project, database):
        start_at_head(project, MODELS / "order.py")
        execute(database, 'ALTER TABLE "order" ADD COLUMN extra VARCHAR(10)')
        project.copy_model(MODELS / "order_with_discount.py")
        before = schema_state(database)
        written = project.versions()
        assert before[0] != []

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert schema_state(database) == before
        assert project.versions() == written


class TestCheckRefusesADatabaseBehindHead:
    def test_one_migration_behind(self, project, database):
        start_at_head(project, MODELS / "order.py")
        project.copy_model(MODELS / "order_with_discount.py")
        project.run_ok("migrate", "-m", "add discount")
        project.run_ok("upgrade")
        project.run_ok("downgrade", "-1")
        before = schema_state(database)

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "Run `protean db upgrade` first." in one_line(result.stderr)
        assert result.stdout == ""
        assert schema_state(database) == before

    def test_a_database_never_upgraded(self, project, database):
        project.copy_model(MODELS / "order.py")
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "protean db upgrade" in one_line(result.stderr)
        assert result.stdout == ""
        assert schema_state(database)[0] == []

    def test_a_revision_the_folder_does_not_have(self, project):
        start_at_head(project, MODELS / "order.py")
        for path in project.versions():
            path.unlink()

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "which the migrations folder does not have" in one_line(result.stderr)
        assert "protean db upgrade" not in one_line(result.stderr)

    def test_two_heads_name_upgrade_heads(self, project):
        start_at_head(project, MODELS / "order.py")
        (initial,) = project.versions()
        project.copy_model(MODELS / "order_with_discount.py")
        project.run_ok("migrate", "-m", "add discount")
        (added,) = set(project.versions()) - {initial}
        # A copy of the new revision under another id also follows the initial
        # one, so the folder has two heads and the database is at neither.
        added.with_name("ffffffffffff_copy.py").write_text(
            added.read_text(encoding="utf-8").replace(
                f"revision: str = {revision_id(added)!r}",
                "revision: str = 'ffffffffffff'",
            ),
            encoding="utf-8",
        )

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "Run `protean db upgrade heads` first." in one_line(result.stderr)

    def test_an_empty_folder_and_an_empty_database_report_each_table(self, project):
        project.copy_model(MODELS / "order.py")
        project.run_ok("init")

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.splitlines() == ["add_table order"]


class TestCheckEnvironmentErrors:
    def test_a_provider_without_migrations(self, project):
        start_at_head(project, MODELS / "order.py")
        project.databases = {"default": {"provider": "memory"}}
        project.copy_model(MODELS / "order.py")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "SCHEMA_MIGRATIONS" in one_line(result.stderr)
        assert result.stdout == ""

    def test_an_unmanaged_provider(self, project, database):
        start_at_head(project, MODELS / "order.py")
        project.databases = {
            "default": {
                "provider": "sqlite",
                "database_uri": sqlite_url(database),
                "managed": False,
            }
        }
        project.copy_model(MODELS / "order.py")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "managed = false" in one_line(result.stderr)
        assert result.stdout == ""

    def test_a_domain_that_does_not_load(self, project):
        start_at_head(project, MODELS / "order.py")

        (project.root / "domain.py").unlink()

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "Error loading Protean domain" in one_line(result.stderr)
        assert result.stdout == ""

    def test_alembic_not_installed(self, project, monkeypatch):
        start_at_head(project, MODELS / "order.py")
        block_alembic(monkeypatch)

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert 'pip install "protean[sqlite]"' in one_line(result.stderr)
        assert result.stdout == ""

    def test_a_missing_migrations_folder(self, project):
        project.copy_model(MODELS / "order.py")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "No migrations found in 'migrations'" in one_line(result.stderr)
        assert result.stdout == ""

    def test_a_database_that_cannot_be_opened(self, project, tmp_path):
        start_at_head(project, MODELS / "order.py")
        unreachable = tmp_path / "missing-folder" / "shop.db"
        project.databases = {
            "default": {"provider": "sqlite", "database_uri": sqlite_url(unreachable)}
        }
        project.copy_model(MODELS / "order.py")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "Could not connect to database" in one_line(result.stderr)
        assert result.stdout == ""

    def test_a_failed_connection_hides_the_password(self, project, monkeypatch):
        start_at_head(project, MODELS / "order.py")
        project.databases = {
            "default": {
                "provider": "memory",
                "database_uri": "postgresql://shop:s3cret@db.internal:5432/shop",
            }
        }
        project.copy_model(MODELS / "order.py")
        monkeypatch.setattr(MemoryDatabase, "ping", lambda self: False)

        result = project.run("check")

        assert result.exit_code == 2, result.output
        stderr = one_line(result.stderr)
        assert "postgresql://shop:***@db.internal:5432/shop" in stderr
        assert "s3cret" not in result.output

    def test_a_domain_that_raises_on_import(self, project):
        start_at_head(project, MODELS / "order.py")
        with (project.root / "domain.py").open("a", encoding="utf-8") as file:
            file.write("\ndef broken(:\n")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "Error loading Protean domain: SyntaxError" in one_line(result.stderr)
        assert result.stdout == ""

    def test_a_revision_file_that_does_not_compile(self, project):
        start_at_head(project, MODELS / "order.py")
        (revision,) = project.versions()
        with revision.open("a", encoding="utf-8") as file:
            file.write("\ndef broken(:\n")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "Cannot compare the database with the migrations in 'migrations'" in (
            one_line(result.stderr)
        )
        assert result.stdout == ""

    def test_an_env_py_that_does_not_run_the_comparison(self, project):
        start_at_head(project, MODELS / "order.py")
        (project.root / "migrations" / "env.py").write_text(
            "# Runs nothing.\n", encoding="utf-8"
        )
        shutil.rmtree(project.root / "migrations" / "__pycache__", ignore_errors=True)
        project.copy_model(MODELS / "order_with_discount.py")

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "did not run Protean's migration environment" in one_line(result.stderr)
        assert result.stdout == ""

    def test_a_provider_that_declares_migrations_without_the_port(
        self, project, monkeypatch
    ):
        start_at_head(project, MODELS / "order.py")
        project.databases = {"default": {"provider": "memory"}}
        project.copy_model(MODELS / "order.py")
        monkeypatch.setattr(
            MemoryDatabase,
            "capabilities",
            property(
                lambda self: (
                    DatabaseCapabilities.IN_MEMORY
                    | DatabaseCapabilities.SCHEMA_MIGRATIONS
                )
            ),
        )

        result = project.run("check")

        assert result.exit_code == 2, result.output
        assert "does not subclass SchemaMigrationDatabasePort" in one_line(
            result.stderr
        )
        assert result.stdout == ""
