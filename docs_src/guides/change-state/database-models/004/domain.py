import os

from elasticsearch.dsl import Keyword

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

domain = Domain(name="Customers")
domain.config["databases"]["default"] = {
    "provider": "elasticsearch",
    "database_uri": {
        "hosts": [os.environ.get("ELASTICSEARCH_HOST", "http://localhost:9200")]
    },
}


# --8<-- [start:multi_database]
class Customer(Aggregate):
    name = String(required=True)
    email = String()


class CustomerWriteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="postgresql",
    schema_name="customers",
):
    pass


class CustomerSearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="customer_index",
):
    name = Keyword()


# --8<-- [end:multi_database]

domain.init()
