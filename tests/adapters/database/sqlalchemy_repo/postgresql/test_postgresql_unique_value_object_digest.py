"""PostgreSQL stores a unique digest for each unique value object field."""

import pytest

from tests.shared import provider_adapter

from ..unique_value_object_cases import UniqueValueObjectCases, registered


@pytest.fixture
def sql_domain(test_domain):
    domain = registered(test_domain)
    yield domain
    provider = provider_adapter(domain, "default")
    provider._metadata.drop_all(provider._engine)
    # The teardown of `test_domain` deletes the rows of every table in here.
    provider._metadata.clear()


@pytest.mark.postgresql
class TestPostgresqlUniqueValueObjects(UniqueValueObjectCases):
    pass
