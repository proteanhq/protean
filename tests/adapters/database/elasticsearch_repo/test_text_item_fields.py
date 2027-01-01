"""``contains`` finds a long or date-shaped item in a list or set stored as strings."""

import contextlib
from enum import Enum
from typing import Annotated

import pytest
from elasticsearch.dsl import Keyword, Text
from elasticsearch.exceptions import NotFoundError

from protean import Aggregate, DatabaseModel
from protean.exceptions import DatabaseError
from protean.fields import field
from protean.utils.query import Q
from tests.shared import provider_adapter

pytestmark = pytest.mark.elasticsearch

TEXT_WITH_WILDCARD = {"type": "text", "fields": {"keyword": {"type": "wildcard"}}}


type Day = Annotated[str, field(choices=["2026-01-01", "alpha"])]


class Bookmark(Aggregate):
    tags: list[str] | None = None
    marks: set[str] | None = None
    names: list[str] = field(default_factory=list)
    days: list[Day] = field(default_factory=list)


class Priority(Enum):
    NONE = ""
    HIGH = "high"


type Label = Annotated[str, field(min_length=0)]


class Ticket(Aggregate):
    priorities: list[Priority] | None = None
    labels: list[Label] | None = None
    names: list[Label] = field(default_factory=list)


class Diary(Aggregate):
    days: list[str] | None = None
    extra: dict[str, str] | None = None


class Rota(Aggregate):
    days: list[str] | None = None


class RotaModel(DatabaseModel, part_of=Rota, schema_name="text_item_rotas"):
    days = Keyword()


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


@pytest.mark.parametrize("size", [300, 10_000, 40_000])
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


@pytest.mark.parametrize(
    ("name", "blank", "other"),
    [
        ("priorities", Priority.NONE, Priority.HIGH),
        ("labels", "", "high"),
        ("names", "", "high"),
    ],
)
def test_contains_matches_an_empty_item(
    repository_on_a_fresh_index, name, blank, other
):
    repository = repository_on_a_fresh_index(Ticket)
    alone, both, without, empty = (
        Ticket(**{name: items}) for items in ([blank], [blank, other], [other], [])
    )
    for ticket in (alone, both, without, empty):
        repository.add(ticket)

    assert set(_ids(repository, **{f"{name}__contains": [blank]})) == {
        alone.id,
        both.id,
    }
    assert _ids(repository, **{f"{name}__contains": [blank, other]}) == [both.id]


def _add_two_days(repository, aggregate_cls):
    january = aggregate_cls(days=["2026-01-01"])
    march = aggregate_cls(days=["2026-03-03"])
    repository.add(january)
    repository.add(march)
    return january, march


def test_the_other_lookups_compare_the_words_of_a_date_shaped_item(
    repository_on_a_fresh_index,
):
    repository = repository_on_a_fresh_index(Diary)
    january, march = _add_two_days(repository, Diary)

    assert _ids(repository, days__any=["2026-01-01"]) == []
    assert _ids(repository, days__overlap=["2026-01-01"]) == []
    assert set(_ids(repository, days__any=["2026"])) == {january.id, march.id}
    assert _ids(repository, days__gt="2026-02-01") == []
    assert _ids(repository, days__gte="2026-01-01") == []
    assert set(_ids(repository, days__lt="2026-02-01")) == {january.id, march.id}
    assert set(_ids(repository, days__lte="2026-01-01")) == {january.id, march.id}


@pytest.mark.parametrize("lookup", ["any", "overlap"])
def test_any_and_overlap_compare_single_lowercase_words(
    repository_on_a_fresh_index, lookup
):
    repository = repository_on_a_fresh_index(Bookmark)
    phrase = Bookmark(tags=["not urgent"])
    capitalized = Bookmark(tags=["Urgent"])
    repository.add(phrase)
    repository.add(capitalized)

    found = _ids(repository, **{f"tags__{lookup}": ["urgent"]})
    assert set(found) == {phrase.id, capitalized.id}
    assert _ids(repository, **{f"tags__{lookup}": ["Urgent"]}) == []
    assert _ids(repository, tags__contains=["Urgent"]) == [capitalized.id]


@pytest.mark.parametrize("with_items", [False, True])
def test_a_sort_reads_the_text_field_and_raises(
    repository_on_a_fresh_index, with_items
):
    repository = repository_on_a_fresh_index(Diary)
    if with_items:
        _add_two_days(repository, Diary)

    with pytest.raises(DatabaseError, match="Fielddata is disabled"):
        repository.query.order_by("days").all()


def test_a_custom_keyword_field_compares_and_sorts_whole_items(
    repository_on_a_fresh_index,
):
    repository = repository_on_a_fresh_index(Rota, RotaModel)
    january, march = _add_two_days(repository, Rota)

    assert _ids(repository, days__contains=["2026-01-01"]) == [january.id]
    assert _ids(repository, days__any=["2026-01-01"]) == [january.id]
    assert _ids(repository, days__overlap=["2026-01-01"]) == [january.id]
    assert _ids(repository, days__gt="2026-02-01") == [march.id]
    assert _ids(repository, days__gte="2026-03-03") == [march.id]
    assert _ids(repository, days__lt="2026-02-01") == [january.id]
    assert _ids(repository, days__lte="2026-01-01") == [january.id]
    found = repository.query.order_by("-days").all().items
    assert [item.id for item in found] == [march.id, january.id]


def test_a_date_shaped_value_in_a_dict_still_maps_as_a_date(
    repository_on_a_fresh_index,
):
    repository = repository_on_a_fresh_index(Diary)
    repository.add(Diary(days=["2026-01-01"], extra={"due": "2026-01-01"}))

    properties = _stored_properties(repository)
    assert properties["days"] == TEXT_WITH_WILDCARD
    assert properties["extra"]["properties"]["due"] == {"type": "date"}


def _recreate_index(test_domain, repository, properties):
    model_cls = repository._dao.database_model_cls
    provider = provider_adapter(test_domain, "default")
    _drop_index(provider, model_cls)
    provider.get_connection().indices.create(
        index=model_cls._index._name, mappings={"properties": properties}
    )
    provider.create_schema()


@pytest.mark.parametrize("old", [{"type": "date"}, {"type": "keyword"}])
def test_an_existing_index_keeps_its_mapping(
    test_domain, repository_on_a_fresh_index, old
):
    repository = repository_on_a_fresh_index(Diary)
    _recreate_index(test_domain, repository, {"days": old})

    repository.add(Diary(days=["2026-01-01"]))

    assert _stored_properties(repository)["days"] == old
    assert _ids(repository, days__contains=["2026-01-01"]) == []


def test_an_existing_index_without_the_field_maps_it_from_the_first_item(
    test_domain,
    repository_on_a_fresh_index,
):
    repository = repository_on_a_fresh_index(Diary)
    _recreate_index(test_domain, repository, {"id": {"type": "keyword"}})

    repository.add(Diary(days=["2026-01-01"]))

    assert _stored_properties(repository)["days"] == {"type": "date"}
    assert _ids(repository, days__contains=["2026-01-01"]) == []
    with pytest.raises(DatabaseError):
        repository.add(Diary(days=["alpha"]))


def test_only_contains_reads_the_subfield(repository_on_a_fresh_index):
    model_cls = repository_on_a_fresh_index(Bookmark)._dao.database_model_cls

    assert model_cls._text_item_fields == {"tags", "marks", "names", "days"}
    assert model_cls._keyword_fields == set()
    assert model_cls._wildcard_fields == set()
