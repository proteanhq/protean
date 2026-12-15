"""These tests need an Elasticsearch service and run in the full suite.

Run them with ``protean test -c FULL``. Each example configures its domain
with an Elasticsearch database. Every test builds the example's indexes under
a prefix and drops them afterwards. The prefix applies to a model's own
``schema_name`` too.
"""

import pytest

from tests.docs.support import load_example
from tests.shared import ELASTICSEARCH_URI, provider_adapter

pytestmark = [pytest.mark.no_test_domain, pytest.mark.elasticsearch]


@pytest.fixture(autouse=True)
def elasticsearch_host(monkeypatch):
    monkeypatch.setenv("ELASTICSEARCH_HOST", ELASTICSEARCH_URI["hosts"][0])


def init(module):
    module.domain.config["databases"]["default"]["NAMESPACE_PREFIX"] = "docs-models"
    module.domain.init()
    return module


def index_mapping(module, aggregate_cls):
    """Create the indexes, return the aggregate's index name and fields, drop them."""
    with module.domain.domain_context():
        index = module.domain.repository_for(aggregate_cls)._database_model._index
        provider = provider_adapter(module.domain, "default")
        provider.create_schema()
        try:
            mapping = provider.get_connection().indices.get_mapping(index=index._name)
        finally:
            provider.drop_schema()
    return index._name, mapping[index._name]["mappings"]["properties"]


def test_field_types_reach_the_index_mapping():
    example = init(load_example("guides/change-state/database-models/002/domain.py"))

    _, properties = index_mapping(example, example.Product)

    assert properties["name"] == {"type": "keyword"}
    assert properties["description"] == {"type": "text", "analyzer": "standard"}


def test_partial_model_keeps_the_default_mapping_for_other_fields():
    example = init(load_example("guides/change-state/database-models/003/domain.py"))

    _, properties = index_mapping(example, example.Article)

    assert properties["body"] == {"type": "text", "analyzer": "english"}
    # The model does not declare these fields, so they keep Protean's default
    # mapping.
    assert properties["title"] == {"type": "keyword"}
    assert properties["category"] == {"type": "keyword"}


def test_an_elasticsearch_provider_uses_the_elasticsearch_model():
    example = init(load_example("guides/change-state/database-models/004/domain.py"))

    with example.domain.domain_context():
        model = example.domain.repository_for(example.Customer)._database_model

    assert issubclass(model, example.CustomerSearchModel)
    assert not issubclass(model, example.CustomerWriteModel)

    index_name, properties = index_mapping(example, example.Customer)

    assert index_name == "docs-models_customer_index"
    assert properties["name"] == {"type": "keyword"}
