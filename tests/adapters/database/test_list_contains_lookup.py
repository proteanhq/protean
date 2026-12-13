"""``contains`` on a typed list takes a list and matches every item.

A scalar value raises ``IncorrectUsageError`` in the query layer on every
adapter. A database that stores a list as JSON refuses ``contains``, ``any``
and ``overlap`` on a list field with ``NotImplementedError``.
"""

from typing import Any

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import List, ValueObject
from protean.utils.query import F, Q
from tests.shared import ELASTICSEARCH_URI, MSSQL_URI, MYSQL_URI, POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


class Item(BaseAggregate):
    name: str
    tags: list[str] | None = None
    labels: List(str, referenced_as="label_list")


class Palette(BaseValueObject):
    colors: list[str]


class Swatch(BaseAggregate):
    palette = ValueObject(Palette)


class Board(BaseAggregate):
    palette = ValueObject(Palette)
    counts: list[int] | None = None


def _database_config(provider: str, tmp_path: Any) -> dict[str, Any]:
    return {
        "memory": {"provider": "memory"},
        "sqlite": {"provider": "sqlite", "database_uri": f"sqlite:///{tmp_path}/t.db"},
        "postgresql": {"provider": "postgresql", "database_uri": POSTGRES_URI},
        "mssql": {"provider": "mssql", "database_uri": MSSQL_URI},
        "mysql": {"provider": "mysql", "database_uri": MYSQL_URI},
        "elasticsearch": {
            "provider": "elasticsearch",
            "database": "elasticsearch",
            "database_uri": ELASTICSEARCH_URI,
        },
    }[provider]


@pytest.fixture
def domain(request, tmp_path):
    domain = Domain(
        name="ListContainsLookup",
        config={"databases": {"default": _database_config(request.param, tmp_path)}},
    )
    try:
        domain.register(Item)
        domain.register(Palette)
        domain.register(Swatch)
        if request.param == "memory":
            domain.register(Board)
        domain.init(traverse=False)

        with domain.domain_context():
            domain.setup_database()
            try:
                yield domain
            finally:
                domain.drop_database()
                domain.databases.close()
    finally:
        domain.close()


@pytest.fixture
def repo(domain):
    repo = domain.repository_for(Item)
    repo.add(Item(name="John Doe", tags=["a", "b"], labels=["a"]))
    repo.add(Item(name="Jane Roe", tags=["c"], labels=["c"]))
    return repo


def _names(items: list[Item]) -> list[str]:
    return sorted(item.name for item in items)


ARRAY_PROVIDERS = [
    "memory",
    pytest.param("postgresql", marks=pytest.mark.postgresql),
    pytest.param("elasticsearch", marks=pytest.mark.elasticsearch),
]

QUERY_LAYER_PROVIDERS = [
    "memory",
    pytest.param("sqlite", marks=pytest.mark.sqlite),
    pytest.param("postgresql", marks=pytest.mark.postgresql),
    pytest.param("elasticsearch", marks=pytest.mark.elasticsearch),
]

JSON_LIST_PROVIDERS = [
    pytest.param("sqlite", marks=pytest.mark.sqlite),
    pytest.param("mssql", marks=pytest.mark.mssql),
    pytest.param("mysql", marks=pytest.mark.mysql),
]


@pytest.mark.parametrize("domain", ARRAY_PROVIDERS, indirect=True)
class TestContainsMatchesEveryItem:
    def test_one_item(self, repo):
        items = repo.query.filter(tags__contains=["a"]).all().items
        assert _names(items) == ["John Doe"]

    def test_every_item_present(self, repo):
        items = repo.query.filter(tags__contains=["a", "b"]).all().items
        assert _names(items) == ["John Doe"]

    def test_one_item_missing(self, repo):
        assert repo.query.filter(tags__contains=["a", "c"]).all().items == []

    def test_tuple(self, repo):
        items = repo.query.filter(tags__contains=("b",)).all().items
        assert _names(items) == ["John Doe"]


@pytest.mark.parametrize("domain", ARRAY_PROVIDERS, indirect=True)
def test_value_object_list_matches_every_item(domain):
    repo = domain.repository_for(Swatch)
    repo.add(Swatch(palette=Palette(colors=["red", "blue"])))
    repo.add(Swatch(palette=Palette(colors=["red"])))

    items = repo.query.filter(palette_colors__contains=["red", "blue"]).all().items

    assert [swatch.palette.colors for swatch in items] == [["red", "blue"]]


SCALAR_CRITERIA = [
    pytest.param(lambda q: q.filter(tags__contains="a"), id="filter-keyword"),
    pytest.param(lambda q: q.exclude(tags__contains="a"), id="exclude-keyword"),
    pytest.param(lambda q: q.filter(~Q(Q(tags__contains="a"))), id="filter-negated"),
    pytest.param(
        lambda q: q.exclude(Q(name="x") | ~Q(tags__contains="a")),
        id="exclude-nested",
    ),
    pytest.param(lambda q: q.filter(Q(["tags__contains", "a"])), id="list-pair"),
]


@pytest.mark.parametrize("domain", QUERY_LAYER_PROVIDERS, indirect=True)
@pytest.mark.parametrize("build", SCALAR_CRITERIA)
def test_scalar_contains_on_a_list_raises(repo, build):
    with pytest.raises(
        IncorrectUsageError,
        match="`contains` on the list field `tags` takes a list",
    ):
        build(repo.query).all()


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
class TestEveryEntryPointRefusesAScalar:
    def test_exists(self, repo):
        with pytest.raises(IncorrectUsageError, match="`tags` takes a list"):
            repo.exists(~Q(tags__contains="a"))

    def test_find_by(self, repo):
        with pytest.raises(IncorrectUsageError, match="`tags` takes a list"):
            repo.find_by(tags__contains="a")

    def test_attribute_name(self, repo):
        with pytest.raises(IncorrectUsageError, match="`label_list` takes a list"):
            repo.query.filter(Q(label_list__contains="a"))

    def test_message_suggests_the_fixes(self, repo):
        with pytest.raises(
            IncorrectUsageError, match=r"Pass `\['a'\]`, or use `tags__any`"
        ):
            repo.query.filter(tags__contains="a")


@pytest.mark.parametrize("domain", JSON_LIST_PROVIDERS, indirect=True)
@pytest.mark.parametrize(
    ("criteria", "lookup", "attribute"),
    [
        ({"tags__contains": ["a"]}, "contains", "tags"),
        ({"tags__any": "a"}, "any", "tags"),
        ({"tags__overlap": ["a"]}, "overlap", "tags"),
        ({"labels__any": "a"}, "any", "label_list"),
    ],
)
def test_element_lookup_on_a_json_list_raises(repo, criteria, lookup, attribute):
    with pytest.raises(
        NotImplementedError,
        match=f"Lookup `{lookup}` on `{attribute}` is not supported",
    ):
        repo.query.filter(**criteria).all()


@pytest.mark.parametrize("domain", JSON_LIST_PROVIDERS, indirect=True)
def test_element_lookup_on_a_json_value_object_list_raises(domain):
    query = domain.repository_for(Swatch).query

    with pytest.raises(
        NotImplementedError,
        match="Lookup `contains` on `palette_colors` is not supported",
    ):
        query.filter(palette_colors__contains=["red"]).all()


@pytest.mark.parametrize(
    "domain",
    [*QUERY_LAYER_PROVIDERS, pytest.param("mssql", marks=pytest.mark.mssql)],
    indirect=True,
)
def test_contains_on_a_string_matches_a_substring(repo):
    items = repo.query.filter(name__contains="Doe").all().items
    assert _names(items) == ["John Doe"]


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
class TestContainsOnOtherFieldsOnMemory:
    def test_column_reference_is_not_refused(self, repo):
        items = repo.query.filter(tags__contains=F("label_list")).all().items
        assert _names(items) == ["Jane Roe", "John Doe"]

    def test_value_object_list_refuses_a_scalar(self, domain):
        query = domain.repository_for(Board).query

        with pytest.raises(IncorrectUsageError, match="`palette_colors` takes a list"):
            query.filter(palette_colors__contains="red")

    def test_value_object_list_matches_every_item(self, domain):
        repo = domain.repository_for(Board)
        repo.add(Board(palette=Palette(colors=["red", "blue"])))
        repo.add(Board(palette=Palette(colors=["red"])))

        items = repo.query.filter(palette_colors__contains=["red", "blue"]).all()

        assert [board.palette.colors for board in items] == [["red", "blue"]]

    def test_list_of_ints_matches_by_equality(self, domain):
        repo = domain.repository_for(Board)
        repo.add(Board(palette=Palette(colors=["x"]), counts=[1, 12]))
        repo.add(Board(palette=Palette(colors=["y"]), counts=[2]))

        items = repo.query.filter(counts__contains=[2]).all().items

        assert [board.counts for board in items] == [[2]]
