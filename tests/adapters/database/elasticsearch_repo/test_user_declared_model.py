import pytest
from elasticsearch.dsl import Keyword, Text

from protean import Aggregate, DatabaseModel
from protean.adapters.database.elasticsearch import ElasticsearchModel
from protean.fields import field
from tests.shared import provider_adapter


class Author(Aggregate):
    name: str | None = field(max_length=50, default=None)
    about: str | None = field(max_length=200, default=None)


class AuthorModel(DatabaseModel, part_of=Author, schema_name="user_declared_authors"):
    id = Keyword()
    name = Text(fields={"raw": Keyword()})
    about = Text()


@pytest.mark.elasticsearch
def test_a_user_declared_model_round_trips_an_aggregate(test_domain):
    test_domain.register(Author)
    test_domain.register(AuthorModel)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        model_cls = test_domain.repository_for(Author)._database_model
        assert issubclass(model_cls, ElasticsearchModel)
        assert issubclass(model_cls, AuthorModel)

        author = Author(name="Jane", about="Writes novels")
        test_domain.repository_for(Author).add(author)

        restored = test_domain.repository_for(Author).get(author.id)
        assert restored.id == author.id
        assert restored.name == "Jane"
        assert restored.about == "Writes novels"
    finally:
        adapter.drop_schema()
