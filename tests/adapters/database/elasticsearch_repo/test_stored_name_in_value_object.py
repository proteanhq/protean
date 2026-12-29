import pytest

from protean import Aggregate, DatabaseModel, ValueObject
from protean.fields import field
from tests.shared import provider_adapter


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)


class Shop(Aggregate):
    name: str | None = field(max_length=50, default=None)
    address: Address | None = None


class ShopModel(DatabaseModel, part_of=Shop, database_type="elasticsearch"):
    address_street = "strt"


@pytest.mark.elasticsearch
def test_an_aggregate_with_a_stored_name_in_a_value_object_loads(test_domain):
    test_domain.register(Address)
    test_domain.register(Shop)
    test_domain.register(ShopModel)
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
