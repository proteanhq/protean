"""Column types the SQLAlchemy adapter picks from a field's Python type.

The providers run against a memory-backed domain and compile the DDL offline,
with no connection. ``test_choices_column_mapping.py`` covers fields declared
with ``choices``. Those fields resolve through a ``Literal``.
"""

from typing import Any

import pytest
from sqlalchemy.dialects import postgresql, sqlite

from protean import Aggregate, Domain
from protean.adapters.database.sqlalchemy import PostgresqlDatabase, SqliteDatabase
from protean.fields import field
from tests.shared import POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


class Profile(Aggregate):
    name: str = field(max_length=50)
    nickname: str | None = field(max_length=50, default=None)
    tags: list[str]
    settings: dict[str, Any] | list[Any] = field(default_factory=dict)
    counts: dict[str, int]


PROVIDERS = {
    "sqlite": (SqliteDatabase, "sqlite:///:memory:", sqlite.dialect()),
    "postgresql": (PostgresqlDatabase, POSTGRES_URI, postgresql.dialect()),
}


def column_type(dialect_name, attribute):
    domain = Domain(
        name="Column types", config={"databases": {"default": {"provider": "memory"}}}
    )
    domain.register(Profile)
    domain.init(traverse=False)
    provider_cls, uri, dialect = PROVIDERS[dialect_name]
    provider = provider_cls(
        name=dialect_name,
        domain=domain,
        config={"provider": dialect_name, "database_uri": uri},
    )
    try:
        with domain.domain_context():
            table = provider.model_for(Profile).__table__
        return table.c[attribute].type.compile(dialect=dialect)
    finally:
        domain.close()


# A bare dialect name as a parameter id is a test marker the suite skips on.
on_both = pytest.mark.parametrize(
    "dialect_name", ["sqlite", "postgresql"], ids=["on-sqlite", "on-postgresql"]
)


class TestColumnTypeFromPythonType:
    @on_both
    def test_a_required_string_is_a_sized_varchar(self, dialect_name):
        assert column_type(dialect_name, "name") == "VARCHAR(50)"

    @on_both
    def test_an_optional_string_is_a_sized_varchar(self, dialect_name):
        """The adapter drops the ``None`` arm of an optional ``str | None`` field."""
        assert column_type(dialect_name, "nickname") == "VARCHAR(50)"

    @pytest.mark.parametrize(
        ("dialect_name", "expected"),
        [("sqlite", "JSON"), ("postgresql", "VARCHAR[]")],
        ids=["on-sqlite", "on-postgresql"],
    )
    def test_a_typed_list_is_a_list_column(self, dialect_name, expected):
        assert column_type(dialect_name, "tags") == expected

    @on_both
    @pytest.mark.parametrize("attribute", ["settings", "counts"])
    def test_a_dict_field_is_a_json_column(self, dialect_name, attribute):
        """Map ``Dict()``, which is ``dict | list``, by its first arm.

        ``dict[str, int]`` maps without its type arguments.
        """
        assert column_type(dialect_name, attribute) == "JSON"
