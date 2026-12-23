"""Tests for ``protean db drop`` on a SQLite file.

Each command loads the domain again, as a new process does.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.migrations import (
    PRODUCT,
    MigrationsProject,
    add_unowned_table,
    assert_db_drop_leaves_the_unowned_table,
    execute,
    make_project,
    row_count,
    setup_and_stamp_head,
    table_names,
)

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

SHOP = Path(__file__).parent / "db_drop_models" / "shop.py"

SHOP_TABLES = {
    "order",
    "order_line",
    "order_summary",
    "crm_customers",
    "outbox",
    "processed_message",
}


@pytest.fixture
def database(tmp_path) -> str:
    return f"sqlite:///{tmp_path / 'shop.db'}"


@pytest.fixture
def project(tmp_path, monkeypatch, database) -> Iterator[MigrationsProject]:
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": {"provider": "sqlite", "database_uri": database}},
    )
    yield project
    project.forget_modules()


def test_drop_removes_the_domains_table_and_leaves_an_unowned_one(project, database):
    """``db drop`` in a new process drops the domain's tables (#2947)."""
    assert_db_drop_leaves_the_unowned_table(project, database)


def test_drop_removes_the_table_of_every_kind_of_element(project, database):
    project.copy_model(SHOP)
    project.run_ok("setup")
    add_unowned_table(database)
    assert table_names(database) == SHOP_TABLES | {"legacy_invoice"}

    project.run_ok("drop", "--yes")

    assert table_names(database) == {"legacy_invoice"}


def test_drop_removes_the_tables_of_an_event_store_that_shares_the_database(
    project, database
):
    project.event_store = {"provider": "sql"}
    project.write(PRODUCT)
    project.run_ok("setup")
    add_unowned_table(database)
    assert table_names(database) == {
        "product",
        "messages",
        "snapshots",
        "legacy_invoice",
    }

    project.run_ok("drop", "--yes")

    assert table_names(database) == {"legacy_invoice"}


def test_drop_leaves_the_tables_of_another_domain_in_the_database(project, database):
    project.copy_model(SHOP)
    project.run_ok("setup")
    project.write(PRODUCT)
    project.run_ok("setup")
    project.add_products("Lamp")

    project.copy_model(SHOP)
    project.run_ok("drop", "--yes")

    assert table_names(database) == {"product"}
    assert row_count(database, "product") == 1


def test_drop_leaves_the_tables_of_an_unmanaged_database(project, database):
    project.write(PRODUCT)
    project.run_ok("setup")
    project.databases["default"]["managed"] = False
    project.write(PRODUCT)

    project.run_ok("drop", "--yes")

    assert table_names(database) == {"product"}


def test_drop_removes_the_event_stores_tables_from_an_unmanaged_database(
    project, database
):
    project.event_store = {"provider": "sql"}
    project.write(PRODUCT)
    project.run_ok("setup")
    project.databases["default"]["managed"] = False
    project.write(PRODUCT)

    project.run_ok("drop", "--yes")

    assert table_names(database) == {"product"}


def test_drop_leaves_a_table_of_another_managed_database(project, database, tmp_path):
    """A table named like an element of another provider stays."""
    other = f"sqlite:///{tmp_path / 'other.db'}"
    project.databases["other"] = {"provider": "sqlite", "database_uri": other}
    project.write(PRODUCT)
    project.run_ok("setup")
    execute(other, "CREATE TABLE product (id INTEGER)")

    project.run_ok("drop", "--yes")

    assert table_names(database) == set()
    assert table_names(other) == {"product"}


def test_a_second_drop_succeeds(project, database):
    project.write(PRODUCT)
    project.run_ok("setup")
    project.run_ok("drop", "--yes")

    project.run_ok("drop", "--yes")

    assert table_names(database) == set()


def test_setup_after_drop_creates_empty_tables(project, database):
    project.write(PRODUCT)
    project.run_ok("setup")
    project.add_products("Lamp")
    assert row_count(database, "product") == 1

    project.run_ok("drop", "--yes")
    project.run_ok("setup")

    assert row_count(database, "product") == 0


def test_drop_leaves_the_alembic_version_table(project, database):
    setup_and_stamp_head(project, PRODUCT)
    assert table_names(database) == {"product", "alembic_version"}

    project.run_ok("drop", "--yes")

    assert table_names(database) == {"alembic_version"}
    assert row_count(database, "alembic_version") == 1
