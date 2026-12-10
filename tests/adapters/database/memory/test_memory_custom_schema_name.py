"""The memory provider stores an aggregate under its database model's ``schema_name``."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.fields import Auto, String
from protean.utils import occ_trace
from tests.shared import provider_adapter


class Customer(BaseAggregate):
    email: String(max_length=100)
    sequence: Auto(increment=True)


class CustomerModel(BaseDatabaseModel):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Customer)
    test_domain.register(CustomerModel, part_of=Customer, schema_name="crm_customers")
    test_domain.init(traverse=False)


def test_records_are_stored_under_the_model_schema_name(test_domain):
    test_domain.repository_for(Customer).add(Customer(email="jane@example.com"))

    session = provider_adapter(test_domain, "default").get_session()

    assert list(session._db["data"]) == ["crm_customers"]


def test_the_auto_increment_counter_is_keyed_by_the_model_schema_name(test_domain):
    test_domain.repository_for(Customer).add(Customer(email="jane@example.com"))

    session = provider_adapter(test_domain, "default").get_session()

    assert dict(session._db["counters"]) == {"crm_customers_sequence": 1}


def test_the_occ_trace_stream_is_keyed_by_the_model_schema_name(test_domain):
    repo = test_domain.repository_for(Customer)
    customer = Customer(email="jane@example.com")
    repo.add(customer)
    loaded = repo.get(customer.id)

    with occ_trace.capture() as events:
        loaded.email = "jane@example.org"
        repo._dao.save(loaded)
        recorded = list(events)

    assert [(e["stream"], e["outcome"]) for e in recorded] == [
        (f"crm_customers:{customer.id}", "committed")
    ]


def test_the_outbox_keeps_its_own_schema_name(test_domain):
    assert test_domain._get_outbox_repo("default")._dao.schema_name == "outbox"
