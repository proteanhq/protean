"""Tests for ``protean db migrate``, ``upgrade`` and ``downgrade`` on SQLite."""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy
from click.testing import Result

from protean.adapters.database.memory import MemoryDatabase
from protean.port.database import DatabaseCapabilities
from tests.support.migrations import (
    PRODUCT,
    PRODUCT_TABLE_WITH_PRICE,
    PRODUCT_TABLE_WITH_SKU,
    PRODUCT_WITH_PHONE,
    PRODUCT_WITH_PRICE,
    PRODUCT_WITH_SKU,
    PRODUCT_WITH_UNIQUE_CODE,
    PRODUCT_WITH_UNIQUE_PHONE,
    PRODUCT_WITH_UNIQUE_SKU,
    PRODUCT_WITH_UNIQUE_SKU_AND_CODE,
    PRODUCT_WITH_UNIQUE_SKU_AND_DESC_INDEX,
    PRODUCT_WITH_UNIQUE_SKU_AND_PRICE,
    MigrationsProject,
    assert_check_is_clean,
    assert_no_change_at_head,
    assert_raw_indexes_migrate,
    columns,
    execute,
    make_project,
    migrate_add_field_and_upgrade,
    migrate_unique_sku,
    pass_copy_from,
    raw_index_model,
    revision_id,
    row_count,
    setup_and_stamp_head,
    table_names,
    unique_constraints,
)

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

# Rich styles Click usage errors and draws them in a panel that wraps to the
# terminal width, so a match on the raw output depends on colour and width.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_PANEL_RE = re.compile(r"[\s\u2500-\u257f]+")


def plain(output: str) -> str:
    """Return ``output`` without ANSI codes, panel borders or line breaks."""
    return _PANEL_RE.sub(" ", _ANSI_RE.sub("", output))


MODELS = Path(__file__).parent / "migration_models"

PRODUCT_WITH_PRICE_AND_LONGER_NAME = PRODUCT_WITH_PRICE.replace(
    "max_length=50", "max_length=100"
)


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


def run_alembic(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PROTEAN_NO_AUTO_LOGGING": "1"}
    env.pop("PROTEAN_DOMAIN", None)
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "migrations/alembic.ini", *args],
        check=False,
        cwd=cwd,
        capture_output=True,
        text=True,
        env=env,
    )


def index_sql(database: Path) -> dict[str, str]:
    connection = sqlite3.connect(database)
    try:
        rows = connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
        ).fetchall()
    finally:
        connection.close()
    return dict(rows)


def table_sql(database: Path, table: str) -> str:
    connection = sqlite3.connect(database)
    try:
        (sql,) = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
    finally:
        connection.close()
    return sql


def start_at_head(project: MigrationsProject, model: Path | str) -> None:
    """Bring the database to head for a model file or a model fragment."""
    if isinstance(model, Path):
        project.copy_model(model)
    else:
        project.write(model)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")


class TestMigrateAndUpgrade:
    def test_a_new_field_becomes_a_column_and_the_rows_stay(self, project, database):
        migrate_add_field_and_upgrade(project)

        assert columns(sqlite_url(database), "product") == {
            "id",
            "name",
            "price",
            "_version",
        }
        assert row_count(sqlite_url(database), "product") == 2

    def test_migrate_reports_the_file_it_wrote(self, project):
        project.write(PRODUCT)
        project.run_ok("init")

        result = project.run_ok("migrate", "-m", "initial")

        [written] = project.versions()
        assert result.output.replace("\n", "") == f"Wrote migration {written}."

    def test_a_longer_field_alters_the_column_in_batch_mode(self, project, database):
        start_at_head(project, PRODUCT)
        project.add_products("Lamp", "Desk")
        project.copy_model(MODELS / "product_with_longer_name.py")

        project.run_ok("migrate", "-m", "longer name")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "longer_name" in v.name)
        source = latest.read_text(encoding="utf-8")
        assert "batch_alter_table" in source
        assert "sa.String(length=100)" in source
        assert row_count(sqlite_url(database), "product") == 2

    def test_upgrade_reports_the_revision(self, project):
        project.write(PRODUCT)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")

        result = project.run_ok("upgrade")

        assert "Upgraded the database to head." in result.output

    def test_an_event_sourced_aggregate_gets_no_table(self, project, database):
        project.copy_model(MODELS / "with_event_sourced_ledger.py")
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")
        project.run_ok("upgrade")

        [initial] = project.versions()
        source = initial.read_text(encoding="utf-8")
        assert "op.create_table('product'" in source
        assert "ledger" not in source
        assert "ledger" not in table_names(sqlite_url(database))

    def test_migrate_needs_a_message(self, project):
        project.write(PRODUCT)
        project.run_ok("init")

        result = project.run("migrate")

        # Current Typer reports "Missing option '--message'". The lowest
        # supported Typer runs the option callback instead, which reports
        # "Invalid value for '--message'". Both name the option.
        assert result.exit_code == 2
        assert "'--message'" in plain(result.output)
        assert project.versions() == []

    def test_migrate_refuses_a_blank_message(self, project):
        project.write(PRODUCT)
        project.run_ok("init")

        result = project.run("migrate", "-m", "  ")

        assert result.exit_code == 2
        assert "describe what the migration changes" in plain(result.output)
        assert project.versions() == []

    def test_the_provider_comes_from_the_folder(self, project, tmp_path):
        shop = tmp_path / "shop.db"
        project.databases = {
            "default": {"provider": "memory"},
            "shop": {"provider": "sqlite", "database_uri": sqlite_url(shop)},
        }
        project.copy_model(MODELS / "shop_product.py")
        project.run_ok("init", "--provider", "shop", "--directory", "migrations/shop")

        project.run_ok("migrate", "-m", "initial", "--directory", "migrations/shop")
        project.run_ok("upgrade", "--directory", "migrations/shop")

        assert "product" in table_names(sqlite_url(shop))


class TestMigrateFindsNoChange:
    def test_an_unchanged_model_writes_no_file(self, project):
        assert_no_change_at_head(project, "sqlite")

    def test_a_table_the_domain_does_not_own_is_left_alone(self, project, database):
        start_at_head(project, PRODUCT)
        connection = sqlite3.connect(database)
        try:
            connection.execute("CREATE TABLE legacy (id INTEGER PRIMARY KEY)")
            connection.commit()
        finally:
            connection.close()

        result = project.run_ok("migrate", "-m", "nothing")
        project.run_ok("upgrade")

        assert "No changes detected; no migration written." in result.output
        assert len(project.versions()) == 1
        assert "legacy" in table_names(sqlite_url(database))


class TestASharedSqlEventStore:
    @pytest.fixture
    def project(self, project) -> MigrationsProject:
        project.event_store = {"provider": "sql"}
        return project

    def test_migrate_and_upgrade_create_the_store_tables(self, project, database):
        start_at_head(project, PRODUCT)

        assert {"product", "messages", "snapshots"} <= table_names(sqlite_url(database))
        assert "The database matches the table definitions." in (
            project.run_ok("check").output
        )
        result = project.run_ok("migrate", "-m", "nothing")
        assert "No changes detected; no migration written." in result.output

    def test_a_copied_model_reads_the_store_from_domain_toml(self, project, database):
        start_at_head(project, MODELS / "product.py")

        assert {"product", "messages", "snapshots"} <= table_names(sqlite_url(database))

    def test_the_migration_renders_the_json_columns_with_the_sa_prefix(self, project):
        project.write(PRODUCT)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")

        [initial] = project.versions()
        source = initial.read_text(encoding="utf-8")
        assert "postgresql.JSONB(none_as_null=True, astext_type=sa.Text())" in source


class TestRawIndexes:
    def test_raw_indexes_are_created_and_compared(self, project, database):
        assert_raw_indexes_migrate(project, sqlite_url(database), "sqlite")

    def test_the_initial_migration_holds_the_raw_index_sql(self, project):
        project.write(raw_index_model("sqlite"))
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")

        [initial] = project.versions()
        source = initial.read_text(encoding="utf-8")
        assert "CREATE INDEX ix_product_raw ON product (lower(name))" in source
        assert "ix_product_other" not in source

    def test_an_unchanged_unnamed_raw_index_is_not_dropped(self, project, database):
        start_at_head(project, MODELS / "unnamed_raw_index.py")
        assert "ix_product_raw" in index_sql(database)

        result = project.run_ok("migrate", "-m", "nothing")

        assert "No changes detected; no migration written." in result.output


class TestATableCopyKeepsItsIndexes:
    """On SQLite, a column change makes the migration copy the table.

    The migration builds the copy from reflection. Reflection leaves out
    expression indexes and DESC order.
    """

    def test_upgrade_and_downgrade_keep_every_index(self, project, database):
        start_at_head(project, MODELS / "copied_indexes.py")
        before = index_sql(database)
        assert {"ix_product_price_desc", "ix_product_raw", "ix_product_raw_price"} <= (
            before.keys()
        )
        project.copy_model(MODELS / "copied_indexes_longer_name.py")

        project.run_ok("migrate", "-m", "longer name")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "longer_name" in v.name)
        assert "batch_alter_table" in latest.read_text(encoding="utf-8")
        assert index_sql(database) == before
        result = project.run_ok("migrate", "-m", "nothing")
        assert "No changes detected; no migration written." in result.output

        project.run_ok("downgrade", "-1")

        assert index_sql(database) == before

    def test_downgrade_restores_an_index_the_model_no_longer_declares(
        self, project, database
    ):
        """The downgrade rebuilds the index from the database, not the model."""
        start_at_head(project, MODELS / "desc_index.py")
        before = index_sql(database)
        assert "DESC" in before["ix_product_price_desc"]
        project.copy_model(MODELS / "desc_index_dropped.py")

        project.run_ok("migrate", "-m", "drop index")
        project.run_ok("upgrade")

        assert "ix_product_price_desc" not in index_sql(database)

        project.run_ok("downgrade", "-1")

        assert index_sql(database) == before

    def test_index_sql_with_a_colon_literal_runs_verbatim(self, project, database):
        """A ``:word`` inside a quoted literal is not read as a bind parameter."""
        start_at_head(project, MODELS / "colon_literal.py")
        before = index_sql(database)
        assert "':draft'" in before["ix_product_tagged"]
        project.copy_model(MODELS / "colon_literal_longer_name.py")

        project.run_ok("migrate", "-m", "longer name")
        project.run_ok("upgrade")

        assert index_sql(database) == before

        project.run_ok("downgrade", "-1")

        assert index_sql(database) == before

    def test_only_the_dropped_column_rebuilds_the_indexes(self, project, database):
        """Adding a column runs without a copy; dropping it in the downgrade copies."""
        start_at_head(project, raw_index_model("sqlite"))
        project.write(
            raw_index_model("sqlite").replace(
                "price: int | None = None",
                "price: int | None = None\n    stock: int | None = None",
            )
        )

        project.run_ok("migrate", "-m", "add stock")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "add_stock" in v.name)
        upgrade, downgrade = latest.read_text(encoding="utf-8").split("def downgrade")
        assert "DROP INDEX IF EXISTS" not in upgrade
        assert "DROP INDEX IF EXISTS main.ix_product_raw" in downgrade
        assert "ix_product_raw" in index_sql(database)

        project.run_ok("downgrade", "-1")

        assert "ix_product_raw" in index_sql(database)


class TestDowngrade:
    def test_minus_one_undoes_the_last_migration(self, project, database):
        migrate_add_field_and_upgrade(project)

        result = project.run_ok("downgrade", "-1")

        assert "Downgraded the database to -1." in result.output
        assert columns(sqlite_url(database), "product") == {"id", "name", "_version"}
        assert row_count(sqlite_url(database), "product") == 2

    def test_sql_prints_the_script_without_connecting(self, project, tmp_path):
        start_at_head(project, PRODUCT)
        unreachable = tmp_path / "missing-folder" / "shop.db"
        project.databases = {
            "default": {"provider": "sqlite", "database_uri": sqlite_url(unreachable)}
        }
        project.write(PRODUCT)

        result = project.run_ok("downgrade", "head:base", "--sql")

        assert "DROP TABLE product" in result.output
        assert "Downgraded" not in result.output
        assert not unreachable.parent.exists()

    def test_sql_without_a_range_is_refused(self, project):
        start_at_head(project, PRODUCT)

        result = project.run("downgrade", "-1", "--sql")

        assert result.exit_code != 0
        assert "Error: downgrade with --sql requires <fromrev>:<torev>" in result.output

    def test_upgrade_sql_prints_the_script(self, project, database):
        project.write(PRODUCT)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")

        result = project.run_ok("upgrade", "--sql")

        assert "CREATE TABLE product" in result.output
        assert "Upgraded" not in result.output
        assert "product" not in table_names(sqlite_url(database))


class TestUpgradeSqlWithATableCopy:
    """On SQLite, a batch block that copies the table needs ``copy_from`` offline."""

    @staticmethod
    def add_migration(
        project: MigrationsProject, before: str, after: str
    ) -> tuple[str, Path]:
        """Start at head on ``before`` and write a migration to ``after``.

        Returns the current revision and the path of the new migration.
        """
        start_at_head(project, before)
        (initial,) = project.versions()
        project.write(after)
        project.run_ok("migrate", "-m", "change")
        (latest,) = set(project.versions()) - {initial}
        assert "op.batch_alter_table('product'" in latest.read_text(encoding="utf-8")
        return revision_id(initial), latest

    @staticmethod
    def assert_refused(result: Result) -> None:
        assert result.exit_code == 1
        assert "This operation cannot proceed in --sql mode" in result.stdout
        assert "copy_from" in result.stdout
        assert "_alembic_tmp_product" not in result.stdout

    @staticmethod
    def copied_table(printed: str) -> list[str]:
        """Return the lines of the printed ``CREATE TABLE`` for the copy."""
        match = re.search(
            r"CREATE TABLE _alembic_tmp_product \((.*?)\n\);", printed, re.DOTALL
        )
        assert match is not None, printed
        assert "ALTER TABLE _alembic_tmp_product RENAME TO product" in printed
        return [line.strip(" ,") for line in match.group(1).strip().splitlines()]

    def test_an_altered_column_needs_copy_from(self, project):
        current, latest = self.add_migration(
            project, PRODUCT_WITH_PRICE, PRODUCT_WITH_PRICE_AND_LONGER_NAME
        )
        self.assert_refused(project.run("upgrade", f"{current}:head", "--sql"))

        pass_copy_from(latest, PRODUCT_TABLE_WITH_PRICE)
        printed = project.run_ok("upgrade", f"{current}:head", "--sql")

        assert self.copied_table(printed.stdout) == [
            "name VARCHAR(100)",
            "price INTEGER",
            "id VARCHAR(36) NOT NULL",
            "_version INTEGER",
            "PRIMARY KEY (id)",
            "UNIQUE (id)",
        ]
        # The table in ``upgrade()`` does nothing for ``downgrade()``.
        self.assert_refused(project.run("downgrade", f"head:{current}", "--sql"))

    def test_a_dropped_column_needs_copy_from(self, project):
        current, latest = self.add_migration(project, PRODUCT_WITH_PRICE, PRODUCT)
        self.assert_refused(project.run("upgrade", f"{current}:head", "--sql"))

        pass_copy_from(latest, PRODUCT_TABLE_WITH_PRICE)
        printed = project.run_ok("upgrade", f"{current}:head", "--sql")

        assert self.copied_table(printed.stdout) == [
            "name VARCHAR(50)",
            "id VARCHAR(36) NOT NULL",
            "_version INTEGER",
            "PRIMARY KEY (id)",
            "UNIQUE (id)",
        ]

    def test_the_downgrade_of_a_dropped_plain_column_needs_no_copy_from(self, project):
        current, _ = self.add_migration(project, PRODUCT_WITH_PRICE, PRODUCT)

        printed = project.run_ok("downgrade", f"head:{current}", "--sql")

        assert "ALTER TABLE product ADD COLUMN price INTEGER;" in printed.stdout
        assert "_alembic_tmp_product" not in printed.stdout

    def test_a_new_unique_constraint_needs_copy_from(self, project):
        current, _ = self.add_migration(
            project, PRODUCT_WITH_SKU, PRODUCT_WITH_UNIQUE_SKU
        )

        self.assert_refused(project.run("upgrade", f"{current}:head", "--sql"))

    def test_a_removed_unique_constraint_needs_its_name_in_copy_from(self, project):
        current, latest = self.add_migration(
            project, PRODUCT_WITH_UNIQUE_SKU, PRODUCT_WITH_SKU
        )
        generated = latest.read_text(encoding="utf-8")
        assert "batch_op.drop_constraint('product_sku_key'" in generated
        self.assert_refused(project.run("upgrade", f"{current}:head", "--sql"))

        pass_copy_from(latest, PRODUCT_TABLE_WITH_SKU, "sa.UniqueConstraint('sku')")
        unnamed = project.run("upgrade", f"{current}:head", "--sql")

        assert unnamed.exit_code == 1
        assert "No such constraint: 'product_sku_key'" in str(unnamed.exception)

        latest.write_text(generated, encoding="utf-8")
        pass_copy_from(
            latest,
            PRODUCT_TABLE_WITH_SKU,
            "sa.UniqueConstraint('sku', name='product_sku_key')",
        )
        printed = project.run_ok("upgrade", f"{current}:head", "--sql")

        assert self.copied_table(printed.stdout) == [
            "name VARCHAR(50)",
            "sku VARCHAR(20)",
            "id VARCHAR(36) NOT NULL",
            "_version INTEGER",
            "PRIMARY KEY (id)",
            "UNIQUE (id)",
        ]

    def test_a_new_nullable_column_needs_copy_from_in_the_downgrade_only(self, project):
        current, latest = self.add_migration(project, PRODUCT, PRODUCT_WITH_PRICE)

        upgrade = project.run_ok("upgrade", f"{current}:head", "--sql")

        assert "ALTER TABLE product ADD COLUMN price" in upgrade.stdout
        self.assert_refused(project.run("downgrade", f"head:{current}", "--sql"))

        # ``downgrade()`` takes the table as it is after the upgrade.
        pass_copy_from(latest, PRODUCT_TABLE_WITH_PRICE, function="downgrade")
        downgrade = project.run_ok("downgrade", f"head:{current}", "--sql")

        assert self.copied_table(downgrade.stdout) == [
            "name VARCHAR(50)",
            "id VARCHAR(36) NOT NULL",
            "_version INTEGER",
            "PRIMARY KEY (id)",
            "UNIQUE (id)",
        ]

    @staticmethod
    def replace_the_change(migration: Path, change: str) -> None:
        """Replace the added ``price`` column in ``upgrade()`` with ``change``."""
        generated = migration.read_text(encoding="utf-8")
        added = "batch_op.add_column(sa.Column('price', sa.Integer(), nullable=True))"
        assert generated.count(added) == 1
        migration.write_text(generated.replace(added, change), encoding="utf-8")
        # A rewrite of the same size within the same second matches the cached
        # bytecode, so Alembic would load the old migration.
        shutil.rmtree(migration.parent / "__pycache__", ignore_errors=True)

    @pytest.mark.parametrize(
        "column",
        [
            "sa.Integer(), nullable=True, server_default=sa.text('0')",
            "sa.Integer(), sa.Computed('1 + 1', persisted=True), nullable=True",
            "sa.Integer(), sa.ForeignKey('category.id', name='fk_price'), nullable=True",
            "sa.Integer(), nullable=True, unique=True",
            "sa.Boolean(create_constraint=True), nullable=True",
        ],
        ids=[
            "sql-expression-default",
            "stored-generated-column",
            "foreign-key",
            "unique",
            "check-from-the-type",
        ],
    )
    def test_a_new_nullable_column_that_copies_the_table_needs_copy_from(
        self, project, column
    ):
        current, latest = self.add_migration(project, PRODUCT, PRODUCT_WITH_PRICE)
        self.replace_the_change(
            latest,
            f"batch_op.add_column(sa.Column('price', {column}))",
        )

        self.assert_refused(project.run("upgrade", f"{current}:head", "--sql"))

    @pytest.mark.parametrize(
        ("column", "definition"),
        [
            (
                "sa.Integer(), nullable=False, server_default='0'",
                "INTEGER DEFAULT '0' NOT NULL",
            ),
            (
                "sa.Integer(), sa.CheckConstraint('price > 0'), nullable=True",
                "INTEGER CHECK (price > 0)",
            ),
        ],
        ids=["string-default", "explicit-check"],
    )
    def test_a_new_plain_column_needs_no_copy_from(self, project, column, definition):
        current, latest = self.add_migration(project, PRODUCT, PRODUCT_WITH_PRICE)
        self.replace_the_change(
            latest,
            f"batch_op.add_column(sa.Column('price', {column}))",
        )

        printed = project.run_ok("upgrade", f"{current}:head", "--sql")

        assert f"ALTER TABLE product ADD COLUMN price {definition};" in printed.stdout
        assert "_alembic_tmp_product" not in printed.stdout

    @pytest.mark.parametrize(
        "change",
        [
            "batch_op.create_foreign_key('fk_name', 'category', ['name'], ['id'])",
            "batch_op.create_check_constraint('ck_name', sa.text('length(name) > 1'))",
            "batch_op.create_primary_key('pk_product', ['id'])",
            "batch_op.drop_constraint('ck_name', type_='check')",
        ],
        ids=["add-foreign-key", "add-check", "add-primary-key", "drop-check"],
    )
    def test_a_constraint_change_written_by_hand_needs_copy_from(self, project, change):
        current, latest = self.add_migration(project, PRODUCT, PRODUCT_WITH_PRICE)
        self.replace_the_change(latest, change)

        self.assert_refused(project.run("upgrade", f"{current}:head", "--sql"))

    @pytest.mark.parametrize(
        ("change", "statement"),
        [
            (
                "batch_op.create_index('ix_name', ['name'])",
                "CREATE INDEX ix_name ON product (name);",
            ),
            ("batch_op.drop_index('ix_name')", "DROP INDEX ix_name;"),
        ],
        ids=["create-index", "drop-index"],
    )
    def test_an_index_change_needs_no_copy_from(self, project, change, statement):
        current, latest = self.add_migration(project, PRODUCT, PRODUCT_WITH_PRICE)
        self.replace_the_change(latest, change)

        printed = project.run_ok("upgrade", f"{current}:head", "--sql")

        assert statement in printed.stdout
        assert "_alembic_tmp_product" not in printed.stdout

    @pytest.mark.parametrize(
        ("model", "index"),
        [
            (raw_index_model("sqlite"), "ix_product_raw"),
            (
                PRODUCT_WITH_PRICE.replace(
                    "(Aggregate)",
                    "(Aggregate, indexes="
                    "[Index('price', desc=['price'], name='ix_price_desc')])",
                ),
                "ix_price_desc",
            ),
            (
                PRODUCT_WITH_PRICE.replace(
                    "(Aggregate)",
                    "(Aggregate, indexes=[Index('price', name='ix_price')])",
                ),
                "ix_price_nl",
            ),
        ],
        ids=["named-raw-index", "desc-index", "sort-index"],
    )
    def test_a_connected_upgrade_rebuilds_an_index_copy_from_leaves_out(
        self, project, database, model, index
    ):
        _, latest = self.add_migration(
            project, model, model.replace("max_length=50", "max_length=100")
        )
        before = index_sql(database)[index]
        pass_copy_from(latest, PRODUCT_TABLE_WITH_PRICE)

        project.run_ok("upgrade")

        assert "VARCHAR(100)" in table_sql(database, "product")
        assert index_sql(database)[index] == before

    def test_a_connected_upgrade_drops_what_copy_from_leaves_out(
        self, project, database, recwarn, caplog
    ):
        indexed = PRODUCT_WITH_PRICE.replace(
            "(Aggregate)", "(Aggregate, indexes=[Index('name', name='ix_name')])"
        )
        assert indexed != PRODUCT_WITH_PRICE
        _, latest = self.add_migration(
            project, indexed, indexed.replace("max_length=50", "max_length=100")
        )
        project.add_products("Lamp")
        assert "ix_name" in index_sql(database)
        price = "sa.Column('price', sa.Integer()), "
        unique = ", sa.UniqueConstraint('id')"
        assert price in PRODUCT_TABLE_WITH_PRICE
        assert unique in PRODUCT_TABLE_WITH_PRICE
        assert "UNIQUE (id)" in table_sql(database, "product")
        pass_copy_from(
            latest, PRODUCT_TABLE_WITH_PRICE.replace(price, "").replace(unique, "")
        )
        recwarn.clear()
        caplog.clear()

        result = project.run_ok("upgrade")

        reported = [
            result.output,
            *(str(warning.message) for warning in recwarn),
            *(record.getMessage() for record in caplog.records),
        ]
        assert not [text for text in reported if "price" in text or "ix_name" in text]
        assert columns(sqlite_url(database), "product") == {"id", "name", "_version"}
        assert "ix_name" not in index_sql(database)
        assert "UNIQUE" not in table_sql(database, "product")
        assert row_count(sqlite_url(database), "product") == 1

    def test_a_connected_upgrade_keeps_an_index_listed_in_copy_from(
        self, project, database
    ):
        indexed = PRODUCT_WITH_PRICE.replace(
            "(Aggregate)", "(Aggregate, indexes=[Index('name', name='ix_name')])"
        )
        _, latest = self.add_migration(
            project, indexed, indexed.replace("max_length=50", "max_length=100")
        )
        pass_copy_from(latest, PRODUCT_TABLE_WITH_PRICE, "sa.Index('ix_name', 'name')")

        project.run_ok("upgrade")

        assert "ix_name" in index_sql(database)
        assert_check_is_clean(project)

    @pytest.mark.parametrize(
        ("items", "kept"),
        [
            ((), False),
            (("sa.Index('ix_product_raw', sa.text('lower(name)'))",), True),
        ],
        ids=["left-out", "listed"],
    )
    def test_a_connected_upgrade_keeps_an_unnamed_raw_index_only_when_listed(
        self, project, database, items, kept
    ):
        named = raw_index_model("sqlite")
        model = named.replace(', name="ix_product_raw"', "")
        assert model != named
        _, latest = self.add_migration(
            project, model, model.replace("max_length=50", "max_length=100")
        )
        (initial,) = set(project.versions()) - {latest}
        source = initial.read_text(encoding="utf-8")
        assert re.search(r"op\.execute\(.*CREATE INDEX ix_product_raw", source)
        assert "ix_product_raw" in index_sql(database)
        pass_copy_from(latest, PRODUCT_TABLE_WITH_PRICE, *items)

        project.run_ok("upgrade")

        assert "VARCHAR(100)" in table_sql(database, "product")
        assert ("ix_product_raw" in index_sql(database)) is kept


class TestTheCommandsCheckTheProvider:
    @pytest.mark.parametrize(
        "command",
        [("migrate", "-m", "initial"), ("upgrade",), ("downgrade", "-1")],
    )
    def test_a_provider_without_migrations_is_refused(self, project, command):
        project.write(PRODUCT)
        project.run_ok("init")
        project.databases = {"default": {"provider": "memory"}}
        project.write(PRODUCT)

        result = project.run(*command)

        assert result.exit_code != 0
        assert "Provider 'default' (memory)" in result.output
        assert "SCHEMA_MIGRATIONS" in result.output
        assert project.versions() == []

    @pytest.mark.parametrize(
        "command",
        [("migrate", "-m", "initial"), ("upgrade",), ("downgrade", "-1")],
    )
    def test_a_flag_without_its_port_is_reported(self, project, command, monkeypatch):
        project.write(PRODUCT)
        project.run_ok("init")
        project.databases = {"default": {"provider": "memory"}}
        project.write(PRODUCT)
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

        result = project.run(*command)

        assert result.exit_code != 0
        assert "Error: " in result.output
        assert "does not subclass SchemaMigrationDatabasePort" in plain(result.output)
        assert "Traceback" not in result.output
        assert project.versions() == []

    @pytest.mark.parametrize(
        "command",
        [("migrate", "-m", "initial"), ("upgrade",), ("downgrade", "-1")],
    )
    def test_an_unknown_provider_type_is_reported(self, project, command):
        project.write(PRODUCT)
        project.run_ok("init")
        project.databases = {"default": {"provider": "no_such_provider"}}
        project.write(PRODUCT)

        result = project.run(*command)

        assert result.exit_code != 0
        assert "Error: " in result.output
        assert "no_such_provider" in plain(result.output)
        assert "Traceback" not in result.output
        assert project.versions() == []

    @pytest.mark.parametrize(
        "command",
        [("migrate", "-m", "initial"), ("upgrade",), ("downgrade", "-1")],
    )
    def test_a_missing_migrations_folder_is_reported(self, project, command):
        project.write(PRODUCT)

        result = project.run(*command)

        assert result.exit_code != 0
        assert "No migrations found in 'migrations'" in result.output
        assert "protean db init" in result.output
        assert not (project.root / "migrations").exists()


class TestPlainAlembic:
    def test_alembic_upgrade_head_runs_the_written_migrations(self, project, database):
        project.write(PRODUCT_WITH_PRICE)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")

        completed = run_alembic(project.root, "upgrade", "head")

        assert completed.returncode == 0, completed.stderr
        assert columns(sqlite_url(database), "product") == {
            "id",
            "name",
            "price",
            "_version",
        }

    def test_alembic_sql_runs_without_connecting(self, project, tmp_path):
        project.write(PRODUCT)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")
        unreachable = tmp_path / "missing-folder" / "shop.db"
        project.databases = {
            "default": {"provider": "sqlite", "database_uri": sqlite_url(unreachable)}
        }
        project.write(PRODUCT)

        completed = run_alembic(project.root, "upgrade", "head", "--sql")

        assert completed.returncode == 0, completed.stderr
        assert "CREATE TABLE product" in completed.stdout
        assert not unreachable.parent.exists()


class TestUniqueConstraintNames:
    def test_a_field_made_unique_gets_a_named_constraint(self, project, database):
        migration = migrate_unique_sku(project)

        source = migration.read_text(encoding="utf-8")
        assert "create_unique_constraint('product_sku_key', ['sku'])" in source
        assert "drop_constraint('product_sku_key', type_='unique')" in source
        assert unique_constraints(sqlite_url(database), "product") == {
            "product_sku_key": ["sku"]
        }
        assert_check_is_clean(project)
        result = project.run_ok("migrate", "-m", "nothing")
        assert "No changes detected; no migration written." in result.output

    def test_a_value_object_that_becomes_unique(self, project, database):
        project.write(PRODUCT_WITH_PHONE)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")
        project.run_ok("upgrade")
        assert unique_constraints(sqlite_url(database), "product") == {}

        project.write(PRODUCT_WITH_UNIQUE_PHONE)
        project.run_ok("migrate", "-m", "unique phone")
        project.run_ok("upgrade")

        assert unique_constraints(sqlite_url(database), "product") == {
            "product_phone_country_code_phone_number_key": [
                "phone_country_code",
                "phone_number",
            ]
        }
        assert_check_is_clean(project)
        project.run_ok("downgrade", "-1")
        assert unique_constraints(sqlite_url(database), "product") == {}

    def test_the_downgrade_drops_the_constraint(self, project, database):
        migrate_unique_sku(project)

        project.run_ok("downgrade", "-1")

        assert unique_constraints(sqlite_url(database), "product") == {}
        project.run_ok("upgrade")
        assert unique_constraints(sqlite_url(database), "product") == {
            "product_sku_key": ["sku"]
        }

    def test_a_field_no_longer_unique_drops_the_constraint(self, project, database):
        migrate_unique_sku(project)
        project.write(PRODUCT_WITH_SKU)

        project.run_ok("migrate", "-m", "plain sku")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "plain_sku" in v.name)
        source = latest.read_text(encoding="utf-8")
        # The name comes from the database, so Alembic marks it as final.
        assert (
            "drop_constraint(batch_op.f('product_sku_key'), type_='unique')" in source
        )
        assert unique_constraints(sqlite_url(database), "product") == {}
        assert_check_is_clean(project)

    def test_a_new_unique_field_gets_a_named_constraint(self, project, database):
        start_at_head(project, PRODUCT_WITH_SKU)
        project.write(PRODUCT_WITH_UNIQUE_CODE)

        project.run_ok("migrate", "-m", "unique code")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "unique_code" in v.name)
        source = latest.read_text(encoding="utf-8")
        assert "create_unique_constraint('product_code_key', ['code'])" in source
        assert "drop_constraint('product_code_key', type_='unique')" in source
        assert unique_constraints(sqlite_url(database), "product") == {
            "product_code_key": ["code"]
        }
        assert_check_is_clean(project)

    def test_a_database_from_setup_matches_at_head(self, project, database):
        setup_and_stamp_head(project, PRODUCT_WITH_UNIQUE_SKU)

        # ``db setup`` leaves the model's constraint unnamed.
        assert unique_constraints(sqlite_url(database), "product") == {None: ["sku"]}
        assert_check_is_clean(project)


class TestRemovalOfAnUnnamedUniqueConstraint:
    """SQLite holds a ``unique=True`` constraint from CREATE TABLE without a name."""

    def migrate_plain_sku(self, project: MigrationsProject) -> tuple[str, str]:
        """Apply a migration for the model, and return its upgrade and downgrade."""
        project.run_ok("migrate", "-m", "plain sku")
        project.run_ok("upgrade")
        latest = next(v for v in project.versions() if "plain_sku" in v.name)
        upgrade, downgrade = latest.read_text(encoding="utf-8").split("def downgrade")
        return upgrade, downgrade

    def use_database(self, project: MigrationsProject, path: Path) -> None:
        """Point the next ``project.write`` at the SQLite file ``path``."""
        project.databases["default"]["database_uri"] = sqlite_url(path)

    def assert_refuses_a_duplicate(self, database: Path, column: str) -> None:
        """Give every row one value, which a unique ``column`` refuses."""
        with pytest.raises(sqlalchemy.exc.IntegrityError, match=f"product.{column}"):
            execute(sqlite_url(database), f"UPDATE product SET {column} = 'A1'")

    def has_unique_id(self, database: Path) -> bool:
        engine = sqlalchemy.create_engine(sqlite_url(database))
        try:
            constraints = sqlalchemy.inspect(engine).get_unique_constraints("product")
        finally:
            engine.dispose()
        return ["id"] in [constraint["column_names"] for constraint in constraints]

    @pytest.mark.parametrize("start", [start_at_head, setup_and_stamp_head])
    def test_check_migrate_upgrade_and_downgrade(self, project, database, start):
        start(project, PRODUCT_WITH_UNIQUE_SKU)
        project.add_products("Lamp", "Desk")
        url = sqlite_url(database)
        assert unique_constraints(url, "product") == {None: ["sku"]}
        assert self.has_unique_id(database)
        project.write(PRODUCT_WITH_SKU)

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.split("\n")[:-1] == ["remove_constraint product.sku"]

        upgrade, downgrade = self.migrate_plain_sku(project)

        assert "naming_convention=" in upgrade
        assert "drop_constraint('product_sku_key', type_='unique')" in upgrade
        assert "naming_convention=" not in downgrade
        assert "create_unique_constraint('product_sku_key', ['sku'])" in downgrade
        assert unique_constraints(url, "product") == {}
        assert self.has_unique_id(database)
        assert row_count(url, "product") == 2
        assert_check_is_clean(project)
        result = project.run_ok("migrate", "-m", "nothing")
        assert "No changes detected; no migration written." in result.output

        project.run_ok("downgrade", "-1")

        assert unique_constraints(url, "product") == {"product_sku_key": ["sku"]}
        assert row_count(url, "product") == 2
        self.assert_refuses_a_duplicate(database, "sku")

        project.run_ok("upgrade")

        assert unique_constraints(url, "product") == {}
        execute(url, "UPDATE product SET sku = 'A1'")
        assert_check_is_clean(project)

    def test_the_other_unique_field_stays_unique(self, project, database):
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU_AND_CODE)
        project.add_products("Lamp", "Desk")
        project.write(PRODUCT_WITH_UNIQUE_CODE)

        self.migrate_plain_sku(project)

        assert unique_constraints(sqlite_url(database), "product") == {
            "product_code_key": ["code"]
        }
        self.assert_refuses_a_duplicate(database, "code")
        assert_check_is_clean(project)

    @pytest.mark.parametrize("start", [start_at_head, setup_and_stamp_head])
    def test_a_matching_model_writes_no_file(self, project, start):
        start(project, PRODUCT_WITH_UNIQUE_SKU_AND_CODE)
        written = project.versions()
        assert len(written) == 1

        assert_check_is_clean(project)
        result = project.run_ok("migrate", "-m", "nothing")

        assert "No changes detected; no migration written." in result.output
        assert project.versions() == written

    def test_another_change_to_the_table_shares_the_copy(self, project, database):
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU)
        project.write(PRODUCT_WITH_SKU.replace("max_length=50", "max_length=80"))

        upgrade, downgrade = self.migrate_plain_sku(project)

        for direction in (upgrade, downgrade):
            assert direction.count("op.batch_alter_table(") == 1
            assert "batch_op.alter_column('name'" in direction
        assert unique_constraints(sqlite_url(database), "product") == {}
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert unique_constraints(sqlite_url(database), "product") == {
            "product_sku_key": ["sku"]
        }

    def test_a_desc_index_survives_the_copies(self, project, database):
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU_AND_DESC_INDEX)
        before = index_sql(database)
        assert "DESC" in before["ix_product_price_desc"]
        project.write(
            PRODUCT_WITH_UNIQUE_SKU_AND_DESC_INDEX.replace(", unique=True", "")
        )

        self.migrate_plain_sku(project)

        assert unique_constraints(sqlite_url(database), "product") == {}
        assert index_sql(database) == before

        project.run_ok("downgrade", "-1")

        assert index_sql(database) == before

    def test_a_new_desc_index_is_created_after_the_copy(self, project, database):
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU_AND_PRICE)
        project.add_products("Lamp", "Desk")
        url = sqlite_url(database)
        project.write(
            PRODUCT_WITH_UNIQUE_SKU_AND_DESC_INDEX.replace(", unique=True", "")
        )

        self.migrate_plain_sku(project)

        assert unique_constraints(url, "product") == {}
        assert "price DESC" in index_sql(database)["ix_product_price_desc"]
        assert row_count(url, "product") == 2
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert unique_constraints(url, "product") == {"product_sku_key": ["sku"]}
        assert index_sql(database) == {}

        project.run_ok("upgrade")

        assert "price DESC" in index_sql(database)["ix_product_price_desc"]

    def test_an_index_that_becomes_desc_is_created_once(self, project, database):
        desc_index = PRODUCT_WITH_UNIQUE_SKU_AND_DESC_INDEX
        start_at_head(project, desc_index.replace(' desc=["price"],', ""))
        before = index_sql(database)
        assert "DESC" not in before["ix_product_price_desc"]
        project.write(desc_index.replace(", unique=True", ""))

        upgrade, _ = self.migrate_plain_sku(project)

        assert upgrade.count("create_index('ix_product_price_desc',") == 1
        assert "price DESC" in index_sql(database)["ix_product_price_desc"]
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert index_sql(database) == before

    def test_a_regenerated_migration_upgrades_a_new_database(
        self, project, database, tmp_path
    ):
        """The downgrade names the constraint, and the new database holds it unnamed."""
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU)
        project.write(PRODUCT_WITH_SKU)
        self.migrate_plain_sku(project)
        project.run_ok("downgrade", "-1")
        next(v for v in project.versions() if "plain_sku" in v.name).unlink()

        self.migrate_plain_sku(project)

        assert unique_constraints(sqlite_url(database), "product") == {}
        self.use_database(project, tmp_path / "second.db")
        project.write(PRODUCT_WITH_SKU)
        project.run_ok("upgrade")
        assert unique_constraints(sqlite_url(tmp_path / "second.db"), "product") == {}
        assert_check_is_clean(project)

    def test_a_named_constraint_is_dropped_from_a_database_that_lacks_the_name(
        self, project, database, tmp_path
    ):
        """The first copy names ``code``'s constraint, and ``db setup`` does not."""
        second = tmp_path / "second.db"
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU_AND_CODE)
        project.write(PRODUCT_WITH_UNIQUE_CODE)
        self.migrate_plain_sku(project)
        self.use_database(project, second)
        project.write(PRODUCT_WITH_UNIQUE_CODE)
        project.run_ok("setup")
        project.alembic("-c", "migrations/alembic.ini", "stamp", "head")
        assert unique_constraints(sqlite_url(second), "product") == {None: ["code"]}

        plain_code = PRODUCT_WITH_UNIQUE_CODE.replace(", unique=True", "")
        self.use_database(project, database)
        project.write(plain_code)
        project.run_ok("migrate", "-m", "plain code")
        for path in (database, second):
            self.use_database(project, path)
            project.write(plain_code)
            project.run_ok("upgrade")

            assert unique_constraints(sqlite_url(path), "product") == {}
            assert_check_is_clean(project)

    def test_the_alembic_check_command_lists_the_removal(self, project, tmp_path):
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU)
        project.write(PRODUCT_WITH_SKU)

        result = run_alembic(tmp_path, "check")

        assert result.returncode != 0
        assert "New upgrade operations detected" in result.stdout + result.stderr
        assert "remove_constraint" in result.stdout + result.stderr

    def test_a_removed_unique_field_comes_back_unique(self, project, database):
        start_at_head(project, PRODUCT_WITH_UNIQUE_SKU)
        project.add_products("Lamp", "Desk")
        url = sqlite_url(database)
        project.write(PRODUCT)

        result = project.run("check")

        assert result.exit_code == 1, result.output
        assert result.stdout.split("\n")[:-1] == [
            "remove_column product.sku",
            "remove_constraint product.sku",
        ]

        self.migrate_plain_sku(project)

        assert columns(url, "product") == {"id", "name", "_version"}
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert columns(url, "product") == {"id", "name", "sku", "_version"}
        assert unique_constraints(url, "product") == {"product_sku_key": ["sku"]}
        assert row_count(url, "product") == 2
