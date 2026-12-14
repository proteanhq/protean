"""Raw query syntax differs per provider.

Memory takes a JSON object of equality criteria, and the SQL providers take SQL.
"""

import re

import pytest

from protean.core.aggregate import BaseAggregate
from protean.exceptions import NotSupportedError
from protean.fields import Integer, String
from protean.port.database import DatabaseCapabilities


class Person(BaseAggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.RAW_QUERIES)
class TestRawQueries:
    def test_provider_declares_raw_queries_capability(self, test_domain):
        provider = test_domain.databases["default"]
        assert DatabaseCapabilities.RAW_QUERIES in provider.capabilities

    def test_raw_query_returns_the_matching_rows(self, test_domain, adapter):
        dao = test_domain.repository_for(Person)._dao
        dao.create(first_name="Murdock", last_name="John", age=7)
        dao.create(first_name="Jean", last_name="John", age=3)
        dao.create(first_name="Bart", last_name="Carrie", age=6)

        if adapter.__class__.database_type == "memory":
            query = '{"last_name": "John"}'
        else:
            query = "SELECT * FROM person WHERE last_name = 'John'"

        results = dao.query.raw(query)

        assert sorted(person.first_name for person in results.items) == [
            "Jean",
            "Murdock",
        ]


class TestRawQueriesNotSupported:
    def test_raw_raises_not_supported_error(self, test_domain, adapter):
        if DatabaseCapabilities.RAW_QUERIES in adapter.capabilities:
            pytest.skip(f"{type(adapter).__name__} declares RAW_QUERIES")

        message = re.escape(
            f"'default' ({type(adapter).__name__}) does not support raw queries"
        )
        with pytest.raises(NotSupportedError, match=message):
            test_domain.databases["default"].raw("SELECT * FROM person")
        with pytest.raises(NotSupportedError, match=message):
            test_domain.repository_for(Person)._dao.query.raw("SELECT * FROM person")
