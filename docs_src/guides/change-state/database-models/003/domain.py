import os

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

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
    title: str = field(max_length=255)
    body: str | None = None
    category: str | None = field(max_length=255, default=None)


class ArticleSearchModel(DatabaseModel, part_of=Article):
    body = ESText(analyzer="english")  # Override only this field
    # title and category use the default mapping


# --8<-- [end:partial]

domain.init()
