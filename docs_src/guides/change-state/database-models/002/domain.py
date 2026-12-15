import os

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import Float, String, Text

domain = Domain(name="Catalog")
domain.config["databases"]["default"] = {
    "provider": "elasticsearch",
    "database_uri": {
        "hosts": [os.environ.get("ELASTICSEARCH_HOST", "http://localhost:9200")]
    },
}


class Product(Aggregate):
    name = String(required=True)
    description = Text()
    price = Float()


# --8<-- [start:field_types]
from elasticsearch.dsl import Keyword
from elasticsearch.dsl import Text as ESText


class ProductSearchModel(
    DatabaseModel,
    part_of=Product,
    database_type="elasticsearch",
    schema_name="catalog_products",
):
    name = Keyword()  # Exact match, no analysis
    description = ESText(analyzer="standard")  # Full-text search


# --8<-- [end:field_types]

domain.init()
