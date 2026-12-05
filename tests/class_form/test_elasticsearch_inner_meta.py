"""An Elasticsearch model refuses an inner ``Meta`` and keeps an inner ``Index``."""

import pytest

from protean.exceptions import ConfigurationError

pytest.importorskip("elasticsearch")

from protean.adapters.database.elasticsearch import (
    ElasticsearchModel,
)


def test_an_inner_meta_on_an_elasticsearch_model_raises():
    with pytest.raises(ConfigurationError, match="class keywords"):

        class OrderModel(ElasticsearchModel):
            class Meta:
                schema_name = "orders"


def test_an_inner_index_on_an_elasticsearch_model_builds():
    class OrderModel(ElasticsearchModel):
        class Index:
            name = "orders"

    assert OrderModel._index._name == "orders"
