"""An Elasticsearch model refuses an inner ``Meta`` and keeps an inner ``Index``."""

import pytest

from protean import Aggregate, Domain
from protean.exceptions import ConfigurationError

pytest.importorskip("elasticsearch")

from protean.adapters.database.elasticsearch import (
    ElasticsearchModel,
)


def test_an_inner_meta_on_an_elasticsearch_model_raises():
    with pytest.raises(
        ConfigurationError, match="as class keywords on the class statement"
    ):

        class OrderModel(ElasticsearchModel):
            class Meta:
                schema_name = "orders"


def test_an_inner_index_on_an_elasticsearch_model_builds():
    class OrderModel(ElasticsearchModel):
        class Index:
            name = "orders"

    assert OrderModel._index._name == "orders"


@pytest.mark.no_test_domain
def test_class_keywords_on_an_elasticsearch_model_register_it():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class OrderModel(
        ElasticsearchModel, domain=shop, part_of=Order, schema_name="orders"
    ):
        pass

    models = [record.cls for record in shop.registry.database_models.values()]
    assert models == [OrderModel]
    assert OrderModel.meta_.part_of is Order
    assert OrderModel.meta_.schema_name == "orders"
