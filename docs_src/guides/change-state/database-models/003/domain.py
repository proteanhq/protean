import os

from protean import Aggregate, DatabaseModel, Domain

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
    title: str
    body: str | None = None
    category: str | None = None


class ArticleSearchModel(DatabaseModel, part_of=Article):
    body = ESText(analyzer="english")  # Override only this field
    # title and category use the default mapping


# --8<-- [end:partial]

domain.init()
