"""Elasticsearch refuses ``exact`` and ``in`` on a list or set field, tested with no server."""

from collections.abc import Iterator
from typing import Any

import pytest

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.adapters.database.elasticsearch import ElasticsearchDAO, ESDatabase
from protean.fields import field
from protean.infra.name_translation import query_names
from protean.utils.query import Q

pytestmark = pytest.mark.no_test_domain


class Palette(ValueObject):
    colors: list[str]


class Point(ValueObject):
    x: int


class Article(Aggregate):
    title: str
    tags: list[str] = field(default_factory=list)
    marks: set[str] = field(default_factory=set)
    labels: list[str] = field(default_factory=list)
    history: list[Any] | None = None
    palette: Palette | None = None
    points: list[Point] | None = None
    corners: list[Point] = field(default_factory=list)


class ArticleModel(DatabaseModel, part_of=Article, database_type="elasticsearch"):
    labels = "label_list"


class Swapped(Aggregate):
    """An aggregate where one field's stored name is another field's name."""

    tags: list[str] = field(default_factory=list)
    label: str | None = field(max_length=255, default=None)


class SwappedModel(DatabaseModel, part_of=Swapped, database_type="elasticsearch"):
    tags = "tag_list"
    label = "tags"


@pytest.fixture
def dao() -> Iterator[ElasticsearchDAO]:
    """Yield the DAO of ``Article``.

    Building the provider creates the client and opens no connection.
    """
    domain = Domain(name="Elasticsearch collection filters")
    domain.register(Article)
    domain.register(ArticleModel)
    domain.register(Palette)
    domain.register(Point)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    with domain.domain_context():
        yield provider.dao_for(Article, provider.model_for(Article, ArticleModel))
    domain.close()


@pytest.fixture
def swapped_dao() -> Iterator[ElasticsearchDAO]:
    """Yield the DAO of ``Swapped``."""
    domain = Domain(name="Elasticsearch swapped names")
    domain.register(Swapped)
    domain.register(SwappedModel)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    with domain.domain_context():
        yield provider.dao_for(Swapped, provider.model_for(Swapped, SwappedModel))
    domain.close()


@pytest.mark.parametrize(
    "name", ["tags", "marks", "labels", "history", "palette__colors"]
)
@pytest.mark.parametrize(
    ("lookup", "value"),
    [("exact", ["a"]), ("exact", None), ("in", [["a"]]), ("in", [])],
)
@pytest.mark.parametrize("negated", [False, True])
def test_a_whole_collection_lookup_raises(dao, name, lookup, value, negated):
    criteria = Q(**{f"{name}__{lookup}": value})

    with pytest.raises(NotImplementedError) as raised:
        dao._build_filters(
            query_names(dao.database_model_cls).stored_criteria(
                ~criteria if negated else criteria
            )
        )

    assert str(raised.value).startswith(
        f"Lookup `{lookup}` on `{name}` is not supported"
    )
    assert f"`{name}__contains` to match items" in str(raised.value)
    assert f"`{name}__isnull`" in str(raised.value)
    assert ("Declare its item type" in str(raised.value)) == (name == "history")


@pytest.mark.parametrize(
    ("criteria", "expected"),
    [
        (Q(title="Kit"), {"term": {"title.keyword": "Kit"}}),
        (Q(title__in=["Kit", "Box"]), {"terms": {"title.keyword": ["Kit", "Box"]}}),
        (Q(tags__any=["a"]), {"terms": {"tags": ["a"]}}),
        (Q(tags__overlap=["a"]), {"terms": {"tags": ["a"]}}),
        (
            Q(tags__isnull=True),
            {"bool": {"must_not": [{"exists": {"field": "tags"}}]}},
        ),
    ],
)
def test_the_other_lookups_build_a_query(dao, criteria, expected):
    assert dao._build_filters(criteria).to_dict() == expected


@pytest.mark.parametrize("name", ["points", "corners"])
@pytest.mark.parametrize("lookup", ["exact", "in"])
def test_a_list_of_value_objects_raises(dao, name, lookup):
    value = [Point(x=1)]
    criteria = Q(**{f"{name}__{lookup}": [value] if lookup == "in" else value})

    with pytest.raises(NotImplementedError) as raised:
        dao._build_filters(criteria)

    assert str(raised.value) == (
        f"Lookup `{lookup}` on `{name}` is not supported: Elasticsearch cannot "
        f"compare a whole list or set. `{name}__any` and `{name}__overlap` match "
        f"single values only, so compare the value objects in Python. Use "
        f"`{name}__isnull` to match a missing value."
    )


def test_a_criterion_with_stored_names_is_refused_by_its_field_name(swapped_dao):
    text = swapped_dao._build_filters(Q(tags="a")).to_dict()
    with pytest.raises(NotImplementedError, match="`exact` on `tags`"):
        swapped_dao._build_filters(Q(tag_list=["a"]))

    assert text == {"term": {"tags": "a"}}
