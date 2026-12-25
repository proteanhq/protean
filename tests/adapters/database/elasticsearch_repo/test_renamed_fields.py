"""An Elasticsearch database model that renames a field with a string."""

import pytest

from protean import Aggregate, DatabaseModel, Q, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from tests.shared import provider_adapter


class Address(ValueObject):
    city = String(max_length=50)


class Customer(Aggregate):
    name: String(max_length=50)
    address = ValueObjectField(Address)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="renamed_customers",
):
    name = "full_name"
    address_city = "town"


@pytest.fixture
def stored(test_domain):
    """Yield the repository and the index name, with the index created and dropped after."""
    test_domain.register(Customer)
    test_domain.register(CustomerModel)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        repo = test_domain.repository_for(Customer)
        yield repo, repo._database_model._index._name
    finally:
        adapter.drop_schema()


def _source(test_domain, index, customer):
    connection = provider_adapter(test_domain).get_connection()
    return connection.get(index=index, id=str(customer.id))["_source"]


@pytest.mark.elasticsearch
def test_a_renamed_field_is_stored_under_its_stored_name(test_domain, stored):
    repo, index = stored
    assert repo._database_model.stored_names() == {
        "id": "id",
        "name": "full_name",
        "address__city": "town",
    }

    customer = Customer(name="Jane", address=Address(city="Pune"))
    repo.add(customer)

    document = _source(test_domain, index, customer)
    assert document["full_name"] == "Jane"
    assert document["town"] == "Pune"
    assert "name" not in document
    assert "address_city" not in document

    restored = repo.get(customer.id)
    assert restored.name == "Jane"
    assert restored.address == Address(city="Pune")


@pytest.mark.elasticsearch
def test_update_all_writes_the_stored_name(test_domain, stored):
    repo, index = stored
    customer = Customer(name="Jane", address=Address(city="Pune"))
    repo.add(customer)

    assert repo._dao.update_all(Q(), {"name": "Kim"}) == 1

    document = _source(test_domain, index, customer)
    assert document["full_name"] == "Kim"
    assert "name" not in document
    assert repo.get(customer.id).name == "Kim"


class HyphenatedModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="hyphenated_customers",
):
    name = "full-name"
    address_city = "home town"


@pytest.mark.elasticsearch
def test_update_all_writes_a_stored_name_that_is_no_identifier(test_domain):
    test_domain.register(Customer)
    test_domain.register(HyphenatedModel)
    test_domain.init(traverse=False)
    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        repo = test_domain.repository_for(Customer)
        customer = Customer(name="Jane", address=Address(city="Pune"))
        repo.add(customer)

        updated = repo._dao.update_all(Q(), {"name": "Kim", "address__city": "Goa"})

        assert updated == 1
        restored = repo.get(customer.id)
        assert restored.name == "Kim"
        assert restored.address == Address(city="Goa")
    finally:
        adapter.drop_schema()
