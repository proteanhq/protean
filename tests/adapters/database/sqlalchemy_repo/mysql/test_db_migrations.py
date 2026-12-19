"""Each test creates its own database on the test server and drops it at the end."""

from collections.abc import Iterator

import pytest

from protean.adapters.database.sqlalchemy import _fit_identifier
from tests.shared import MARIADB_URI, MYSQL_URI
from tests.support.migrations import (
    LONG_UNIQUE_FIELD,
    PRODUCT_WITH_SKU,
    MigrationsProject,
    assert_check_is_clean,
    assert_check_matches_at_head,
    assert_no_change_at_head,
    assert_raw_indexes_migrate,
    columns,
    fresh_database,
    make_project,
    migrate_add_field_and_upgrade,
    migrate_long_unique_field,
    migrate_unique_sku,
    row_count,
    unique_constraints,
)

pytestmark = [pytest.mark.mysql, pytest.mark.no_test_domain]


@pytest.fixture(
    params=[
        pytest.param((MYSQL_URI, "mysql"), id="mysql"),
        pytest.param((MARIADB_URI, "mariadb"), id="mariadb"),
    ]
)
def server(request) -> tuple[str, str]:
    """Return the server URL and the dialect name SQLAlchemy reports for it."""
    return request.param


@pytest.fixture
def database(server) -> Iterator[str]:
    with fresh_database(server[0]) as url:
        yield url


@pytest.fixture
def project(tmp_path, monkeypatch, database) -> Iterator[MigrationsProject]:
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": {"provider": "mysql", "database_uri": database}},
        "uuid",
    )
    yield project
    project.forget_modules()


def test_a_new_field_becomes_a_column_and_the_rows_stay(project, database):
    migrate_add_field_and_upgrade(project)

    assert columns(database, "product") == {"id", "name", "price", "_version"}
    assert row_count(database, "product") == 2


def test_an_unchanged_model_writes_no_file(project, server):
    assert_no_change_at_head(project, server[1])


def test_check_finds_an_unchanged_model_matches(project, server):
    assert_check_matches_at_head(project, server[1])


def test_raw_indexes_are_created_and_compared(project, database, server):
    assert_raw_indexes_migrate(project, database, server[1])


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
        migrate_unique_sku(project)
        project.write(PRODUCT_WITH_SKU)

        project.run_ok("migrate", "-m", "plain sku")
        project.run_ok("upgrade")

        assert unique_constraints(database, "product") == {}
        assert_check_is_clean(project)

    def test_a_name_of_64_characters_stays_whole(self, project, database):
        migration = migrate_long_unique_field(project)

        name = f"product_{LONG_UNIQUE_FIELD}_key"
        assert _fit_identifier(name, 64) == name
        assert f"create_unique_constraint('{name}'" in migration.read_text(
            encoding="utf-8"
        )
        assert unique_constraints(database, "product") == {name: [LONG_UNIQUE_FIELD]}
        project.run_ok("downgrade", "-1")
        assert unique_constraints(database, "product") == {}
