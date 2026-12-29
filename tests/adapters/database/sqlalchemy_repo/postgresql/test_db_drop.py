"""Dropping the tables of a PostgreSQL domain, in a database made for each test."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from protean import Aggregate, Domain
from protean.fields import field
from tests.shared import POSTGRES_URI, provider_adapter
from tests.support.migrations import (
    add_unowned_table,
    assert_db_drop_leaves_the_unowned_table,
    execute,
    fresh_database,
    make_project,
    table_names,
)

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]


@pytest.fixture
def database() -> Iterator[str]:
    with fresh_database(POSTGRES_URI) as url:
        yield url


@contextmanager
def _new_provider(url: str, **settings: str) -> Iterator[Any]:
    """Yield the provider of a newly built domain that owns the table ``book``."""
    domain = Domain(name="Bookshop")
    domain.config["databases"]["default"] = {
        "provider": "postgresql",
        "database_uri": url,
        **settings,
    }

    class Book(Aggregate):
        title: str | None = field(max_length=100, default=None)

    domain.register(Book)

    domain.init(traverse=False)
    try:
        with domain.domain_context():
            yield provider_adapter(domain)
    finally:
        domain.close()


def _create_tables(url: str, **settings: str) -> None:
    with _new_provider(url, **settings) as provider:
        provider.create_schema()


def _drop_tables(url: str, **settings: str) -> None:
    with _new_provider(url, **settings) as provider:
        assert not provider._metadata.tables
        provider.drop_schema()


def test_a_new_provider_drops_the_tables_another_provider_created(database):
    """``drop_schema`` drops the tables no earlier call registered (#2947)."""
    _create_tables(database)
    add_unowned_table(database)
    assert table_names(database) == {"book", "legacy_invoice"}

    _drop_tables(database)

    assert table_names(database) == {"legacy_invoice"}


def test_drop_leaves_a_table_of_the_same_name_in_another_schema(database):
    execute(database, "CREATE SCHEMA sales")
    _create_tables(database)
    _create_tables(database, schema="sales")
    assert table_names(database, "public") == {"book"}
    assert table_names(database, "sales") == {"book"}

    _drop_tables(database, schema="sales")

    assert table_names(database, "public") == {"book"}
    assert table_names(database, "sales") == set()


def test_db_drop_removes_the_domains_table_and_leaves_an_unowned_one(
    tmp_path, monkeypatch, database
):
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": {"provider": "postgresql", "database_uri": database}},
    )
    assert_db_drop_leaves_the_unowned_table(project, database)
