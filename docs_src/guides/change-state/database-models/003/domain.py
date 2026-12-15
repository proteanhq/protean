import os

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String, Text

domain = Domain(name="Publishing")
domain.config["databases"]["default"] = {
    "provider": "elasticsearch",
    "database_uri": {
        "hosts": [os.environ.get("ELASTICSEARCH_HOST", "http://localhost:9200")]
    },
}


# --8<-- [start:partial]
from elasticsearch.dsl import Text as ESText


class Article(Aggregate):
    title = String(required=True)
    body = Text()
    category = String()


class ArticleSearchModel(DatabaseModel, part_of=Article):
    body = ESText(analyzer="english")  # Override only this field
    # title and category use the default mapping


# --8<-- [end:partial]

domain.init()
