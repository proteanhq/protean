"""Elasticsearch refuses ``exact`` and ``in`` on a list or set field, tested with no server."""

from collections.abc import Iterator
from typing import Any

import pytest

from protean import Aggregate, Domain, ValueObject
from protean.adapters.database.elasticsearch import ElasticsearchDAO, ESDatabase
from protean.fields import List, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.query import Q

pytestmark = pytest.mark.no_test_domain


class Palette(ValueObject):
    colors: list[str]


class Article(Aggregate):
    title: str
    tags: list[str] = field(default_factory=list)
    marks: set[str] = field(default_factory=set)
    labels = List(str, referenced_as="label_list")
    history: list[Any] | None = None
    palette = ValueObjectField(Palette)


@pytest.fixture
def dao() -> Iterator[ElasticsearchDAO]:
    """Yield the DAO of ``Article``.

    Building the provider creates the client and opens no connection.
    """
    domain = Domain(name="Elasticsearch collection filters")
    domain.register(Article)
    domain.register(Palette)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    with domain.domain_context():
        yield provider.dao_for(Article, provider.model_for(Article, None))
    domain.close()


@pytest.mark.parametrize(
    "name", ["tags", "marks", "labels", "label_list", "history", "palette_colors"]
)
@pytest.mark.parametrize(
    ("lookup", "value"),
    [("exact", ["a"]), ("exact", None), ("in", [["a"]]), ("in", [])],
)
@pytest.mark.parametrize("negated", [False, True])
def test_a_whole_collection_lookup_raises(dao, name, lookup, value, negated):
    criteria = Q(**{f"{name}__{lookup}": value})

    with pytest.raises(NotImplementedError) as raised:
        dao._build_filters(~criteria if negated else criteria)

    assert str(raised.value).startswith(
        f"Lookup `{lookup}` on `{name}` is not supported"
    )
    assert f"`{name}__any` or `{name}__overlap`" in str(raised.value)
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
