# --8<-- [start:full]
import os

from elasticsearch import dsl

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Articles")
domain.config["databases"]["default"] = {
    "provider": "elasticsearch",
    "database_uri": {
        "hosts": [os.environ.get("ELASTICSEARCH_HOST", "http://localhost:9200")]
    },
}


class Article(Aggregate):
    title: str | None = None
    body: str | None = None
    category: str | None = field(max_length=255, default=None)


class ArticleModel(DatabaseModel, part_of=Article, schema_name="articles"):
    # Full-text search with .keyword subfield for exact match
    title = dsl.Text(analyzer="standard", fields={"keyword": dsl.Keyword()})
    # Full-text search only
    body = dsl.Text(analyzer="english")
    # category is not listed: auto-mapped as Keyword from the aggregate


domain.init()
# --8<-- [end:full]
