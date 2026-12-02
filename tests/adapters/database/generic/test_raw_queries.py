"""Raw query syntax differs per provider, so these tests check only the capability gate."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.exceptions import NotSupportedError
from protean.fields import Integer, String
from protean.port.database import DatabaseCapabilities
from tests.shared import provider_adapter


class Person(BaseAggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)


@pytest.mark.raw_queries
class TestRawQueries:
    def test_provider_declares_raw_queries_capability(self, test_domain):
        provider = test_domain.databases["default"]
        assert DatabaseCapabilities.RAW_QUERIES in provider.capabilities

    def test_raw_does_not_raise_not_supported_error(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            first_name="John", last_name="Doe", age=25
        )

        provider = provider_adapter(test_domain, "default")
        db_class = provider.__class__.database_type
        if db_class == "memory":
            query = '{"first_name": "John"}'
        else:
            query = "SELECT 1"

        try:
            result = provider.raw(query)
        except NotSupportedError:
            pytest.fail(
                "raw() raised NotSupportedError on a RAW_QUERIES-capable provider"
            )
        assert result is not None
