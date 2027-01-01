"""PostgreSQL column types for free-form and typed list fields.

The model builds against a memory-backed domain, and the DDL compiles offline
with no connection.
"""

import typing
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from protean import Aggregate, Domain
from protean.adapters.database.sqlalchemy import PostgresqlDatabase
from protean.fields import FieldSpec, field
from tests.shared import POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


class Shelf(Aggregate):
    name: str | None = field(max_length=50, default=None)
    declared_list: list[Any] = field(default_factory=list)
    any_list: list[Any]
    dict_rows: list[dict[str, Any]]
    optional_any_list: list[Any] | None = None
    optional_dict_rows: list[dict[str, Any]] | None = None
    typing_list: typing.List[Any] | None = None  # noqa: UP006 (the spelling under test)
    list_or_dict: list[Any] | dict[str, Any] | None = None
    dict_or_list: dict[str, Any] | list[Any] | None = None
    strings: list[str]
    integers: list[int] = field(default_factory=list)
    dicts = FieldSpec(
        list[dict],
        content_type=FieldSpec(dict | list, default=dict),
        default=list,
    )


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
        "optional_dict_rows",
        "typing_list",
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
