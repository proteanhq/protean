"""The example's ``CustomerModel`` stores ``name`` in the column ``full_name``."""

import pytest

from tests.docs.support import load_example
from tests.shared import provider_adapter

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def example():
    module = load_example("guides/change-state/database-models/005/domain.py")
    yield module
    module.domain.close()


def test_the_model_reports_the_stored_names(example):
    assert example.CustomerModel.stored_names() == {
        "id": "id",
        "name": "full_name",
        "email": "email",
    }


def test_a_customer_saves_and_loads_through_the_renamed_column(example):
    with example.domain.domain_context():
        repo = example.domain.repository_for(example.Customer)
        table = repo._dao.database_model_cls.__table__
        assert {column.name for column in table.columns} == {
            "id",
            "_version",
            "full_name",
            "email",
        }
        provider_adapter(example.domain).create_schema()

        customer = example.Customer(name="Jane")
        repo.add(customer)

        assert repo.get(customer.id).name == "Jane"
