"""``contains`` finds a long or date-shaped item in a list or set stored as strings."""

import contextlib

import pytest
from elasticsearch.dsl import Keyword, Text
from elasticsearch.exceptions import NotFoundError

from protean import Aggregate, DatabaseModel
from protean.fields import List, String
from protean.utils.query import Q
from tests.shared import provider_adapter

pytestmark = pytest.mark.elasticsearch

TEXT_WITH_WILDCARD = {"type": "text", "fields": {"keyword": {"type": "wildcard"}}}


class Bookmark(Aggregate):
    tags: list[str] | None = None
    marks: set[str] | None = None
    names = List(content_type=String())
    days = List(content_type=String(choices=["2026-01-01", "alpha"]))


class Pamphlet(Aggregate):
    tags: list[str] | None = None
    marks: list[str] | None = None


class PamphletModel(DatabaseModel, part_of=Pamphlet, schema_name="text_item_pamphlets"):
    tags = Text(fields={"keyword": Keyword()})


def _drop_index(provider, model_cls):
    with contextlib.suppress(NotFoundError):
        model_cls._index.delete(using=provider.get_connection())


@pytest.fixture
def repository_on_a_fresh_index(test_domain):
    """Return a function that builds the repository of an aggregate on an empty index."""
    created = []

    def build(aggregate_cls, *models):
        test_domain.register(aggregate_cls)
        for model in models:
            test_domain.register(model)
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        repository = test_domain.repository_for(aggregate_cls)
        model_cls = repository._dao.database_model_cls
        # An index left by an earlier run would keep its old mapping.
        _drop_index(provider, model_cls)
        created.append((provider, model_cls))
        provider.create_schema()
        return repository

    yield build

    for provider, model_cls in created:
        _drop_index(provider, model_cls)


def _stored_properties(repository) -> dict:
    index_name = repository._dao.database_model_cls._index._name
    connection = repository._dao.provider.get_connection()
    mapping = connection.indices.get_mapping(index=index_name)
    return mapping[index_name]["mappings"]["properties"]


def _ids(repository, **filters):
    return [item.id for item in repository.query.filter(**filters).all().items]


@pytest.mark.parametrize("size", [300, 10_000])
def test_contains_matches_a_long_item(repository_on_a_fresh_index, size):
    repository = repository_on_a_fresh_index(Bookmark)
    long_item = "x" * size
    with_long_item = Bookmark(tags=[long_item, "a"])
    repository.add(with_long_item)
    repository.add(Bookmark(tags=["a"]))

    assert _ids(repository, tags__contains=[long_item]) == [with_long_item.id]


@pytest.mark.parametrize("name", ["tags", "marks", "names", "days"])
def test_a_date_shaped_first_item_leaves_the_field_as_text(
    repository_on_a_fresh_index, name
):
    repository = repository_on_a_fresh_index(Bookmark)
    collection = set if name == "marks" else list
    dated = Bookmark(**{name: collection(["2026-01-01"])})
    plain = Bookmark(**{name: collection(["alpha"])})
    repository.add(dated)
    repository.add(plain)

    assert _stored_properties(repository)[name] == TEXT_WITH_WILDCARD
    assert _ids(repository, **{f"{name}__contains": ["2026-01-01"]}) == [dated.id]
    assert _ids(repository, **{f"{name}__contains": ["alpha"]}) == [plain.id]


def test_contains_filters_joined_with_or_match_date_shaped_items(
    repository_on_a_fresh_index,
):
    repository = repository_on_a_fresh_index(Bookmark)
    first, second, other = (
        Bookmark(tags=[item]) for item in ("2026-01-01", "2026-02-02", "2026-03-03")
    )
    for bookmark in (first, second, other):
        repository.add(bookmark)

    either = Q(tags__contains=["2026-01-01"]) | Q(tags__contains=["2026-02-02"])
    found = repository.query.filter(either).all().items

    assert {item.id for item in found} == {first.id, second.id}


def test_a_custom_model_keeps_its_own_mapping(repository_on_a_fresh_index):
    repository = repository_on_a_fresh_index(Pamphlet, PamphletModel)

    properties = _stored_properties(repository)
    assert properties["tags"] == {
        "type": "text",
        "fields": {"keyword": {"type": "keyword"}},
    }
    assert properties["marks"] == TEXT_WITH_WILDCARD
    assert repository._dao.database_model_cls._text_item_fields == {"marks"}


def test_only_contains_reads_the_subfield(repository_on_a_fresh_index):
    model_cls = repository_on_a_fresh_index(Bookmark)._dao.database_model_cls

    assert model_cls._text_item_fields == {"tags", "marks", "names", "days"}
    assert model_cls._keyword_fields == set()
    assert model_cls._wildcard_fields == set()
