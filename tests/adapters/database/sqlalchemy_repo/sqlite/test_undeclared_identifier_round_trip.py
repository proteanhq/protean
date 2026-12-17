"""An aggregate that declares no identifier keeps the injected ``id`` on SQLite."""

import pytest

from protean import Aggregate
from protean.fields import field
from tests.shared import provider_adapter


class Customer(Aggregate):
    name: str
    tags: list[str] = field(default_factory=list)


@pytest.fixture
def customer_repository(test_domain):
    test_domain.register(Customer)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    repository = test_domain.repository_for(Customer)
    table = repository._dao.database_model_cls.__table__
    table.drop(provider._engine, checkfirst=True)
    table.create(provider._engine)
    return repository


@pytest.mark.sqlite
def test_an_aggregate_with_no_declared_identifier_round_trips(customer_repository):
    customer = Customer(name="Ann", tags=["vip"])
    customer_repository.add(customer)

    loaded = customer_repository.get(customer.id)

    assert loaded.id == customer.id
    assert loaded.name == "Ann"
    assert loaded.tags == ["vip"]
