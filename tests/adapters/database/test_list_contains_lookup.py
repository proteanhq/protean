"""``contains`` on a typed list or set takes a list and matches every item.

A scalar value raises ``IncorrectUsageError`` in the query layer on every
adapter. A database that stores a list as JSON refuses ``contains``, ``any``
and ``overlap`` on a list or set field with ``NotImplementedError``.
"""

import uuid
from enum import Enum
from typing import Annotated, Any

import pytest
from sqlalchemy import Column

from protean import Aggregate, DatabaseModel, ValueObject
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.utils.query import F, Q
from tests.shared import (
    ELASTICSEARCH_URI,
    MARIADB_URI,
    MSSQL_URI,
    MYSQL_URI,
    POSTGRES_URI,
)

pytestmark = pytest.mark.no_test_domain


class Level(Enum):
    LOW = "low"
    HIGH = "high"


type Rank = Annotated[str, field(choices=["JUDGE", "x y", "judge", "x"])]


class Item(Aggregate):
    name: str
    tags: list[str] | None = None
    labels: list[str] = field(default_factory=list)
    marks: set[str] | None = None
    levels: list[Level] | None = None
    refs: list[uuid.UUID] | None = None
    ranks: list[Rank] = field(default_factory=list)


def _item_model(provider: str) -> type[DatabaseModel]:
    """Return a model that stores ``labels`` as ``label_list`` on ``provider``."""
    database_type = "mysql" if provider == "mariadb" else provider

    class ItemModel(DatabaseModel, part_of=Item, database_type=database_type):
        labels = (
            "label_list"
            if provider in ("memory", "elasticsearch")
            else Column("label_list")
        )

    return ItemModel


class Palette(ValueObject):
    colors: list[str]


class Swatch(Aggregate):
    palette: Palette | None = None


class Board(Aggregate):
    palette: Palette | None = None
    counts: list[int] | None = None


def _database_config(provider: str, tmp_path: Any) -> dict[str, Any]:
    return {
        "memory": {"provider": "memory"},
        "sqlite": {"provider": "sqlite", "database_uri": f"sqlite:///{tmp_path}/t.db"},
        "postgresql": {"provider": "postgresql", "database_uri": POSTGRES_URI},
        "mssql": {"provider": "mssql", "database_uri": MSSQL_URI},
        "mysql": {"provider": "mysql", "database_uri": MYSQL_URI},
        "mariadb": {"provider": "mysql", "database_uri": MARIADB_URI},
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
        domain.register(_item_model(request.param))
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


REF = uuid.UUID("12345678-1234-5678-1234-567812345678")


@pytest.fixture
def repo(domain):
    repo = domain.repository_for(Item)
    repo.add(
        Item(
            name="John Doe",
            tags=["a", "b"],
            labels=["a"],
            marks={"a", "b"},
            levels=[Level.LOW, Level.HIGH],
            refs=[REF],
        )
    )
    repo.add(Item(name="Jane Roe", tags=["c"], labels=["c"], marks={"c"}))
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
    pytest.param("mariadb", marks=pytest.mark.mysql),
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

    def test_attribute_name(self, repo):
        items = repo.query.filter(labels__contains=["a"]).all().items
        assert _names(items) == ["John Doe"]

    def test_set_field(self, repo):
        assert _names(repo.query.filter(marks__contains=["a"]).all().items) == [
            "John Doe"
        ]
        assert repo.query.filter(marks__contains=["a", "c"]).all().items == []

    def test_enum_items(self, repo):
        items = repo.query.filter(levels__contains=[Level.HIGH]).all().items
        assert _names(items) == ["John Doe"]

    def test_uuid_items(self, repo):
        items = repo.query.filter(refs__contains=[REF]).all().items
        assert _names(items) == ["John Doe"]


@pytest.mark.parametrize("domain", ARRAY_PROVIDERS, indirect=True)
@pytest.mark.parametrize(
    ("value", "matches"),
    [
        (["JUDGE"], True),
        (["x y"], True),
        (["judge"], False),
        (["x"], False),
    ],
)
def test_items_match_whole_and_case_sensitive(domain, value, matches):
    repo = domain.repository_for(Item)
    repo.add(Item(name="Case", tags=["JUDGE", "x y"], labels=[]))

    items = repo.query.filter(tags__contains=value).all().items

    assert _names(items) == (["Case"] if matches else [])


@pytest.mark.parametrize("domain", ARRAY_PROVIDERS, indirect=True)
@pytest.mark.parametrize(
    ("value", "matches"),
    [
        (["JUDGE"], True),
        (["x y"], True),
        (["judge"], False),
        (["x"], False),
    ],
)
def test_choices_items_match_whole_and_case_sensitive(domain, value, matches):
    repo = domain.repository_for(Item)
    repo.add(Item(name="Case", labels=[], ranks=["JUDGE", "x y"]))

    items = repo.query.filter(ranks__contains=value).all().items

    assert _names(items) == (["Case"] if matches else [])


@pytest.mark.parametrize("domain", ARRAY_PROVIDERS, indirect=True)
def test_value_object_list_matches_every_item(domain):
    repo = domain.repository_for(Swatch)
    repo.add(Swatch(palette=Palette(colors=["red", "blue"])))
    repo.add(Swatch(palette=Palette(colors=["red"])))

    items = repo.query.filter(palette__colors__contains=["red", "blue"]).all().items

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
        match="`contains` on `tags` takes a list",
    ):
        build(repo.query).all()


BAD_VALUES = [
    pytest.param({"name__contains": ["Doe"]}, "on the text field `name`", id="str"),
    pytest.param({"tags__contains": [["a"]]}, "itself a collection", id="nested"),
    pytest.param({"tags__contains": []}, "at least one item", id="empty"),
    pytest.param({"tags__contains": ["a", None]}, "no `None` item", id="none-item"),
    pytest.param({"marks__contains": "a"}, "`marks` takes a list", id="set-field"),
]


@pytest.mark.parametrize("domain", QUERY_LAYER_PROVIDERS, indirect=True)
@pytest.mark.parametrize(("criteria", "message"), BAD_VALUES)
def test_filter_refuses_a_value_the_field_cannot_take(repo, criteria, message):
    with pytest.raises(IncorrectUsageError, match=message):
        repo.query.filter(**criteria)


@pytest.mark.parametrize("domain", QUERY_LAYER_PROVIDERS, indirect=True)
@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda dao, q: dao.count(q), id="count"),
        pytest.param(lambda dao, q: dao.delete_all(q), id="delete_all"),
        pytest.param(lambda dao, q: dao.update_all(q, {"name": "x"}), id="update_all"),
    ],
)
def test_dao_methods_that_take_a_q_refuse_a_scalar(repo, call):
    with pytest.raises(IncorrectUsageError, match="`tags` takes a list"):
        call(repo._dao, Q(tags__contains="a"))

    assert _names(repo.query.all().items) == ["Jane Roe", "John Doe"]


@pytest.mark.parametrize("domain", ["memory"], indirect=True)
class TestEveryEntryPointRefusesAScalar:
    def test_exists(self, repo):
        with pytest.raises(IncorrectUsageError, match="`tags` takes a list"):
            repo.exists(~Q(tags__contains="a"))

    def test_find_by(self, repo):
        with pytest.raises(IncorrectUsageError, match="`tags` takes a list"):
            repo.find_by(tags__contains="a")

    def test_a_field_with_a_stored_name_of_its_own(self, repo):
        with pytest.raises(IncorrectUsageError, match="`labels` takes a list"):
            repo.query.filter(Q(labels__contains="a"))

    def test_message_shows_the_list_to_pass(self, repo):
        with pytest.raises(IncorrectUsageError, match=r"Pass `\['a'\]`\.$"):
            repo.query.filter(tags__contains="a")

    @pytest.mark.parametrize("value", [None, {"a"}])
    def test_message_asks_for_a_list_when_the_value_is_no_item(self, repo, value):
        with pytest.raises(IncorrectUsageError, match=r"Pass a list\.$"):
            repo.query.filter(tags__contains=value)


@pytest.mark.parametrize("domain", JSON_LIST_PROVIDERS, indirect=True)
@pytest.mark.parametrize(
    ("criteria", "lookup", "attribute"),
    [
        ({"tags__contains": ["a"]}, "contains", "tags"),
        ({"tags__any": "a"}, "any", "tags"),
        ({"tags__overlap": ["a"]}, "overlap", "tags"),
        ({"labels__any": "a"}, "any", "labels"),
        ({"marks__contains": ["a"]}, "contains", "marks"),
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
        match="Lookup `contains` on `palette__colors` is not supported",
    ):
        query.filter(palette__colors__contains=["red"]).all()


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
        items = repo.query.filter(tags__contains=F("labels")).all().items
        assert _names(items) == ["Jane Roe", "John Doe"]

    def test_value_object_list_refuses_a_scalar(self, domain):
        query = domain.repository_for(Board).query

        with pytest.raises(IncorrectUsageError, match="`palette__colors` takes a list"):
            query.filter(palette__colors__contains="red")

    def test_value_object_list_matches_every_item(self, domain):
        repo = domain.repository_for(Board)
        repo.add(Board(palette=Palette(colors=["red", "blue"])))
        repo.add(Board(palette=Palette(colors=["red"])))

        items = repo.query.filter(palette__colors__contains=["red", "blue"]).all()

        assert [board.palette.colors for board in items] == [["red", "blue"]]

    def test_list_of_ints_matches_by_equality(self, domain):
        repo = domain.repository_for(Board)
        repo.add(Board(palette=Palette(colors=["x"]), counts=[1, 12]))
        repo.add(Board(palette=Palette(colors=["y"]), counts=[2]))

        items = repo.query.filter(counts__contains=[2]).all().items

        assert [board.counts for board in items] == [[2]]


@pytest.mark.elasticsearch
@pytest.mark.parametrize("domain", ["elasticsearch"], indirect=True)
class TestContainsOnElasticsearch:
    def test_column_reference_is_refused(self, repo):
        with pytest.raises(NotImplementedError, match=r"F\('labels'\)"):
            repo.query.filter(tags__contains=F("labels")).all()

    def test_lookup_refuses_a_target_that_is_not_a_list(self, repo):
        lookup = repo._dao.provider._get_lookup("contains")(
            "tags", "ab", database_model_cls=repo._dao.database_model_cls
        )

        with pytest.raises(IncorrectUsageError, match="`tags` takes a list"):
            lookup.as_expression()


@pytest.mark.parametrize(
    "domain",
    [pytest.param("elasticsearch", marks=pytest.mark.elasticsearch)],
    indirect=True,
)
def test_only_contains_reads_the_keyword_sub_field_of_list_items(domain):
    model_cls = domain.repository_for(Item)._dao.database_model_cls

    assert {"tags", "marks", "levels", "refs", "ranks"} <= model_cls._text_item_fields
    assert not {"tags", "marks", "levels", "refs", "ranks"} & model_cls._keyword_fields
