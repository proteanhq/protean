"""An Elasticsearch database model that renames a field with a string."""

import pytest

from protean import Aggregate, DatabaseModel
from protean.fields import String
from tests.shared import provider_adapter


class Customer(Aggregate):
    name: String(max_length=50)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="renamed_customers",
):
    name = "full_name"


@pytest.mark.elasticsearch
def test_a_renamed_field_is_stored_under_its_stored_name(test_domain):
    test_domain.register(Customer)
    test_domain.register(CustomerModel)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        model_cls = test_domain.repository_for(Customer)._database_model
        assert model_cls.stored_names() == {"id": "id", "name": "full_name"}

        customer = Customer(name="Jane")
        test_domain.repository_for(Customer).add(customer)

        document = adapter.get_connection().get(
            index=model_cls._index._name, id=str(customer.id)
        )["_source"]
        assert document["full_name"] == "Jane"
        assert "name" not in document

        restored = test_domain.repository_for(Customer).get(customer.id)
        assert restored.name == "Jane"
    finally:
        adapter.drop_schema()
