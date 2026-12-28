"""The Elasticsearch model of an aggregate with ``@computed`` fields, read with no server."""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, ValueObject
from protean.adapters.database.elasticsearch import ESDatabase
from protean.fields import computed, field


class Money(ValueObject):
    amount: int = 0

    @computed
    def doubled(self) -> int:
        return self.amount * 2


class Invoice(Aggregate):
    city: str = field(max_length=50)
    price: Money

    @computed
    def total(self) -> int:
        return self.price.amount + 1

    @computed
    def label(self) -> str:
        return f"Invoice from {self.city}"

    @computed
    def deposit(self) -> Money:
        return Money(amount=self.price.amount * 3)


@pytest.fixture
def model_cls() -> Iterator[type]:
    """Yield the model ``ESDatabase`` builds for ``Invoice``.

    Building the provider creates the client and opens no connection.
    """
    domain = Domain(name="Computed Elasticsearch fields")
    domain.register(Money)
    domain.register(Invoice)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    with domain.domain_context():
        yield provider.model_for(Invoice)
    domain.close()


@pytest.mark.no_test_domain
class TestComputedFields:
    def test_the_mapping_takes_the_return_types(self, model_cls):
        properties = model_cls._index.to_dict()["mappings"]["properties"]

        assert properties["total"]["type"] == "integer"
        assert properties["price_doubled"]["type"] == "integer"
        assert "label" in properties

    def test_a_document_stores_the_values_and_a_load_ignores_them(self, model_cls):
        document = model_cls.from_entity(Invoice(city="Pune", price=Money(amount=5)))
        assert document.total == 6
        assert document.price_doubled == 10
        assert document.label == "Invoice from Pune"

        assert document.deposit_amount == 15

        document.total = document.price_doubled = document.deposit_amount = 999
        loaded = model_cls.to_entity(document)

        assert loaded.total == 6
        assert loaded.price.doubled == 10
        assert loaded.deposit == Money(amount=15)
