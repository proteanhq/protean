"""PostgreSQL column types for free-form and typed list fields.

The model builds against a memory-backed domain, and the DDL compiles offline
with no connection.
"""

import typing
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from protean import Domain
from protean.adapters.database.sqlalchemy import PostgresqlDatabase
from protean.core.aggregate import BaseAggregate
from protean.fields import Dict, Integer, List, String
from tests.shared import POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


class Shelf(BaseAggregate):
    name: String(max_length=50)
    declared_list: List()
    any_list: list[Any]
    dict_rows: list[dict[str, Any]]
    optional_any_list: list[Any] | None = None
    bare_list: list | None = None
    optional_dict_rows: list[dict[str, Any]] | None = None
    typing_list: typing.List | None = None  # noqa: UP006 (the spelling under test)
    optional_items: list[Any | None] | None = None
    object_list: list[object] | None = None
    list_or_dict: list[Any] | dict[str, Any] | None = None
    dict_or_list: dict[str, Any] | list[Any] | None = None
    strings: list[str]
    integers: List(content_type=Integer())
    dicts: List(content_type=Dict())


def column_type(attribute: str) -> str:
    domain = Domain(
        name="List column types",
        config={"databases": {"default": {"provider": "memory"}}},
    )
    domain.register(Shelf)
    domain.init(traverse=False)
    provider = PostgresqlDatabase(
        name="postgresql",
        domain=domain,
        config={"provider": "postgresql", "database_uri": POSTGRES_URI},
    )
    try:
        with domain.domain_context():
            table = provider.model_for(Shelf).__table__
        return table.c[attribute].type.compile(dialect=postgresql.dialect())
    finally:
        domain.close()


@pytest.mark.parametrize(
    "attribute",
    [
        "declared_list",
        "any_list",
        "dict_rows",
        "optional_any_list",
        "bare_list",
        "optional_dict_rows",
        "typing_list",
        "optional_items",
        "object_list",
    ],
)
def test_a_free_form_list_is_a_json_column(attribute):
    assert column_type(attribute) == "JSON"


@pytest.mark.parametrize("attribute", ["list_or_dict", "dict_or_list"])
def test_a_union_of_a_list_and_a_dict_is_a_json_column(attribute):
    assert column_type(attribute) == "JSON"


@pytest.mark.parametrize(
    ("attribute", "expected"),
    [("strings", "VARCHAR[]"), ("integers", "INTEGER[]"), ("dicts", "JSON[]")],
)
def test_a_list_with_an_item_type_is_an_array_column(attribute, expected):
    assert column_type(attribute) == expected
