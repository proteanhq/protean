import pytest

from protean import Aggregate, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from tests.shared import provider_adapter


class Address(ValueObject):
    street: String(max_length=50, referenced_as="strt")


class Shop(Aggregate):
    name: String(max_length=50)
    address = ValueObjectField(Address)


@pytest.mark.elasticsearch
def test_an_aggregate_with_referenced_as_in_a_value_object_loads(test_domain):
    test_domain.register(Address)
    test_domain.register(Shop)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        repo = test_domain.repository_for(Shop)
        shop = Shop(name="Corner", address=Address(street="Main"))
        repo.add(shop)

        loaded = repo.get(shop.id)

        assert loaded.id == shop.id
        assert loaded.name == "Corner"
        assert loaded.address == Address(street="Main")
    finally:
        adapter.drop_schema()
