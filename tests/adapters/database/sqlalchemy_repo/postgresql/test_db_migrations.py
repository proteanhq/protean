"""Each test creates its own database on the test server and drops it at the end."""

from collections.abc import Iterator

import pytest
import sqlalchemy

from protean.adapters.database.sqlalchemy import _fit_identifier
from tests.shared import POSTGRES_URI
from tests.support.migrations import (
    LONG_UNIQUE_FIELD,
    PRODUCT,
    PRODUCT_WITH_SKU,
    PRODUCT_WITH_UNIQUE_SKU,
    MigrationsProject,
    assert_check_is_clean,
    assert_no_change_at_head,
    assert_raw_indexes_migrate,
    columns,
    fresh_database,
    make_project,
    migrate_add_field_and_upgrade,
    migrate_long_unique_field,
    migrate_unique_sku,
    row_count,
    setup_and_stamp_head,
    table_names,
    unique_constraints,
)

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]

# Nothing listens on port 1, so a connection attempt fails at once.
UNREACHABLE_URI = "postgresql://postgres:postgres@localhost:1/postgres"


@pytest.fixture
def database() -> Iterator[str]:
    with fresh_database(POSTGRES_URI) as url:
        yield url


def postgresql(url: str, **extra: str) -> dict:
    return {"default": {"provider": "postgresql", "database_uri": url, **extra}}


@pytest.fixture
def project(tmp_path, monkeypatch, database) -> Iterator[MigrationsProject]:
    project = make_project(tmp_path, monkeypatch, postgresql(database), "uuid")
    yield project
    project.forget_modules()


def test_a_new_field_becomes_a_column_and_the_rows_stay(project, database):
    migrate_add_field_and_upgrade(project)

    assert columns(database, "product") == {"id", "name", "price", "_version"}
    assert row_count(database, "product") == 2


def test_an_unchanged_model_writes_no_file(project):
    assert_no_change_at_head(project, "postgresql")


def test_an_unchanged_model_in_a_custom_schema_writes_no_file(project, database):
    engine = sqlalchemy.create_engine(database)
    try:
        with engine.begin() as connection:
            connection.execute(sqlalchemy.text("CREATE SCHEMA custom"))
    finally:
        engine.dispose()
    project.databases = postgresql(database, schema="custom")

    assert_no_change_at_head(project, "postgresql")

    assert {"product", "counter", "alembic_version"} <= table_names(
        database, schema="custom"
    )
    assert table_names(database, schema="public") == set()


def test_raw_indexes_are_created_and_compared(project, database):
    assert_raw_indexes_migrate(project, database, "postgresql")


def test_upgrade_sql_runs_while_the_database_is_unreachable(project):
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.databases = postgresql(UNREACHABLE_URI)
    project.write(PRODUCT)

    result = project.run_ok("upgrade", "base:head", "--sql")

    assert "CREATE TABLE public.product" in result.output
    assert "Upgraded" not in result.output


class TestUniqueConstraintNames:
    def test_the_upgrade_and_downgrade_name_the_constraint(self, project, database):
        migrate_unique_sku(project)

        assert unique_constraints(database, "product") == {"product_sku_key": ["sku"]}
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert unique_constraints(database, "product") == {}
        project.run_ok("upgrade")
        assert unique_constraints(database, "product") == {"product_sku_key": ["sku"]}

    def test_a_field_no_longer_unique_drops_the_constraint(self, project, database):
        # PostgreSQL names the constraint ``product_sku_key`` itself, so this
        # test holds with or without the migration naming it.
        migrate_unique_sku(project)
        project.write(PRODUCT_WITH_SKU)

        project.run_ok("migrate", "-m", "plain sku")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "plain_sku" in v.name)
        source = latest.read_text(encoding="utf-8")
        assert "drop_constraint(op.f('product_sku_key'), 'product'" in source
        assert unique_constraints(database, "product") == {}
        assert_check_is_clean(project)

    def test_a_constraint_from_create_table_is_dropped_by_its_name(
        self, project, database
    ):
        """PostgreSQL names a constraint that CREATE TABLE leaves unnamed."""
        project.write(PRODUCT_WITH_UNIQUE_SKU)
        project.run_ok("init")
        project.run_ok("migrate", "-m", "initial")
        project.run_ok("upgrade")
        assert unique_constraints(database, "product") == {"product_sku_key": ["sku"]}
        project.write(PRODUCT_WITH_SKU)

        result = project.run("check")
        assert result.exit_code == 1, result.output
        assert "remove_constraint product.product_sku_key" in result.stdout

        project.run_ok("migrate", "-m", "plain sku")
        project.run_ok("upgrade")

        latest = next(v for v in project.versions() if "plain_sku" in v.name)
        source = latest.read_text(encoding="utf-8")
        assert "drop_constraint(op.f('product_sku_key'), 'product'" in source
        assert "naming_convention" not in source
        assert unique_constraints(database, "product") == {}
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert unique_constraints(database, "product") == {"product_sku_key": ["sku"]}

    def test_a_database_from_setup_matches_at_head(self, project, database):
        setup_and_stamp_head(project, PRODUCT_WITH_UNIQUE_SKU)

        assert unique_constraints(database, "product") == {"product_sku_key": ["sku"]}
        assert_check_is_clean(project)

    def test_a_long_name_is_cut_to_the_limit(self, project, database):
        migration = migrate_long_unique_field(project)

        name = _fit_identifier(f"product_{LONG_UNIQUE_FIELD}_key", 63)
        assert len(name) == 63
        assert f"create_unique_constraint('{name}'" in migration.read_text(
            encoding="utf-8"
        )
        assert unique_constraints(database, "product") == {name: [LONG_UNIQUE_FIELD]}
        assert_check_is_clean(project)
        project.run_ok("downgrade", "-1")
        assert unique_constraints(database, "product") == {}
