"""``exact`` and ``in`` compare the whole collection, or raise ``NotImplementedError``."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from protean import Aggregate, ValueObject
from protean.fields import List, field
from protean.fields import ValueObject as ValueObjectField
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q

pytestmark = pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER
)


class Point(ValueObject):
    x: int
    y: int


class Article(Aggregate):
    tags: list[str] = field(default_factory=list)
    marks: set[str] = field(default_factory=set)
    notes: list[str | None] | None = None
    points = List(content_type=ValueObjectField(Point))


class Ledger(Aggregate):
    history: list[str] | None


class Reading(Aggregate):
    levels: list[float] = field(default_factory=list)
    keys: set[UUID] = field(default_factory=set)


class Tariff(Aggregate):
    counts: dict[str, int] | None = None
    opens: dict[str, time] | None = None
    days: dict[str, date] | None = None
    stamps: dict[str, datetime] | None = None
    lengths: dict[str, timedelta] | None = None
    prices: dict[str, Decimal] | None = None
    blobs: dict[str, bytes] | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Point)
    test_domain.register(Article)
    test_domain.register(Ledger)
    test_domain.register(Reading)
    test_domain.register(Tariff)
    test_domain.init(traverse=False)


def _provider(test_domain):
    return test_domain.config["databases"]["default"]["provider"]


@pytest.fixture
def compares_collections(test_domain):
    if _provider(test_domain) == "elasticsearch":
        pytest.skip("Elasticsearch refuses `exact` and `in` on a list or set field")


def _save(test_domain, name, rows):
    """Save one article per row and return a function that maps results to row labels."""
    repo = test_domain.repository_for(Article)
    labels = {}
    for label, value in rows.items():
        article = Article(**{name: value})
        repo.add(article)
        labels[article.id] = label

    def matched(*args, exclude=False, **kwargs):
        query = repo._dao.query
        query = (query.exclude if exclude else query.filter)(*args, **kwargs)
        return {labels[item.id] for item in query.all().items}

    return matched


@pytest.mark.usefixtures("db", "compares_collections")
class TestAListField:
    @pytest.fixture
    def matched(self, test_domain, db):
        return _save(
            test_domain,
            "tags",
            {
                "ab": ["a", "b"],
                "ba": ["b", "a"],
                "aab": ["a", "a", "b"],
                "empty": [],
            },
        )

    @pytest.mark.parametrize(
        ("criteria", "expected"),
        [
            ({"tags": ["a", "b"]}, {"ab"}),
            ({"tags": ("a", "b")}, {"ab"}),
            ({"tags": []}, {"empty"}),
            ({"tags": ["a"]}, set()),
            ({"tags__in": [["a", "b"], []]}, {"ab", "empty"}),
            ({"tags__in": (("b", "a"),)}, {"ba"}),
            ({"tags__in": []}, set()),
        ],
    )
    def test_matches_the_rows_with_an_equal_list(self, matched, criteria, expected):
        everything = {"ab", "ba", "aab", "empty"}

        assert matched(**criteria) == expected
        assert matched(Q(**criteria)) == expected
        assert matched(exclude=True, **criteria) == everything - expected
        assert matched(~Q(**criteria)) == everything - expected

    def test_none_matches_no_empty_list(self, matched):
        assert matched(tags=None) == set()


@pytest.mark.usefixtures("db", "compares_collections")
def test_a_list_filter_is_case_sensitive(test_domain):
    matched = _save(test_domain, "tags", {"upper": ["A"], "lower": ["a"]})

    assert matched(tags=["A"]) == {"upper"}
    assert matched(tags=["a"]) == {"lower"}
    assert matched(tags__in=[["A"]]) == {"upper"}
    assert matched(tags__in=[["a"]]) == {"lower"}


@pytest.mark.usefixtures("db", "compares_collections")
@pytest.mark.parametrize("number", [float("nan"), float("inf")])
def test_a_list_filter_by_a_number_json_cannot_write_matches_no_row(
    test_domain, number
):
    repo = test_domain.repository_for(Reading)
    reading = Reading(levels=[1.5])
    repo.add(reading)
    query = repo._dao.query

    assert query.filter(levels=[number]).all().items == []
    assert query.filter(levels__in=[[number]]).all().items == []
    [found] = query.filter(levels__in=[[number], [1.5]]).all().items
    assert found.id == reading.id
    [kept] = query.exclude(levels=[number]).all().items
    assert kept.id == reading.id


@pytest.mark.usefixtures("db", "compares_collections")
@pytest.mark.parametrize("change", [str, str.upper, lambda text: text.replace("-", "")])
def test_a_set_of_uuids_matches_any_spelling_of_the_text(test_domain, change):
    repo = test_domain.repository_for(Reading)
    keys = {uuid4(), uuid4()}
    reading = Reading(keys=keys)
    repo.add(reading)
    repo.add(Reading(keys={uuid4()}))
    texts = [change(str(key)) for key in keys]

    for criteria in ({"keys": texts}, {"keys__in": [texts]}):
        [found] = repo._dao.query.filter(**criteria).all().items

        assert found.id == reading.id


@pytest.mark.usefixtures("db", "compares_collections")
class TestASetField:
    @pytest.fixture
    def matched(self, test_domain, db):
        return _save(
            test_domain, "marks", {"ab": {"a", "b"}, "a": {"a"}, "empty": set()}
        )

    @pytest.mark.parametrize(
        ("criteria", "expected"),
        [
            ({"marks": {"b", "a"}}, {"ab"}),
            ({"marks": ["b", "a", "b"]}, {"ab"}),
            ({"marks": ("b", "a")}, {"ab"}),
            ({"marks": []}, {"empty"}),
            ({"marks__in": [{"b", "a"}]}, {"ab"}),
            ({"marks__in": [["b", "a"]]}, {"ab"}),
            ({"marks__in": [["b", "a"], ["a", "a"]]}, {"ab", "a"}),
            ({"marks__in": {frozenset({"b", "a"})}}, {"ab"}),
        ],
    )
    def test_matches_the_rows_with_an_equal_set(self, matched, criteria, expected):
        everything = {"ab", "a", "empty"}

        assert matched(**criteria) == expected
        assert matched(exclude=True, **criteria) == everything - expected


@pytest.mark.usefixtures("db", "compares_collections")
class TestAnOptionalList:
    @pytest.fixture
    def matched(self, test_domain, db):
        return _save(
            test_domain,
            "notes",
            {"a_none": ["a", None], "a": ["a"], "empty": [], "none": None},
        )

    @pytest.mark.parametrize(
        ("criteria", "expected"),
        [
            ({"notes": ["a", None]}, {"a_none"}),
            ({"notes": ["a"]}, {"a"}),
            ({"notes": []}, {"empty"}),
            ({"notes__in": [None, ["a"]]}, {"a"}),
            ({"notes__in": [None]}, set()),
            ({"notes__in": []}, set()),
        ],
    )
    def test_a_filter_and_its_negation_leave_out_the_none_row(
        self, matched, criteria, expected
    ):
        rows_with_a_list = {"a_none", "a", "empty"}

        assert matched(**criteria) == expected
        assert matched(exclude=True, **criteria) == rows_with_a_list - expected
        assert matched(~Q(**criteria)) == rows_with_a_list - expected


@pytest.mark.usefixtures("db", "compares_collections")
def test_a_list_of_value_objects_compares_every_field(test_domain):
    matched = _save(
        test_domain,
        "points",
        {"near": [Point(x=1, y=2)], "far": [Point(x=1, y=9)]},
    )
    target = [Point(x=1, y=2)]

    if _provider(test_domain) == "postgresql":
        with pytest.raises(NotImplementedError, match="`exact` on `points`"):
            matched(points=target)
        with pytest.raises(NotImplementedError, match="`in` on `points`"):
            matched(points__in=[target])
        return

    assert matched(points=target) == {"near"}
    assert matched(points__in=[target]) == {"near"}
    assert matched(exclude=True, points=target) == {"far"}


@pytest.mark.usefixtures("db")
@pytest.mark.parametrize(
    ("name", "value", "other"),
    [
        ("counts", 1, 2),
        ("opens", time(9, 30, 0, 500), time(17)),
        ("days", date(2024, 5, 9), date(2025, 1, 1)),
        (
            "stamps",
            datetime(2024, 5, 9, 11, tzinfo=UTC),
            datetime(2025, 1, 1, tzinfo=UTC),
        ),
        ("lengths", timedelta(days=-1, microseconds=7), timedelta(hours=2)),
        ("prices", Decimal("10.50"), Decimal(-3)),
        ("blobs", b"\xff\x00", b"a"),
    ],
)
def test_a_dict_filter_matches_the_equal_dict(test_domain, name, value, other):
    provider = _provider(test_domain)
    if provider == "elasticsearch":
        pytest.skip("A dict filter on Elasticsearch is not covered here")
    repo = test_domain.repository_for(Tariff)
    tariff = Tariff(**{name: {"k": value}})
    repo.add(tariff)
    repo.add(Tariff(**{name: {"k": other}}))

    for criteria in ({name: {"k": value}}, {f"{name}__in": [{"k": value}, None]}):
        query = repo._dao.query.filter(**criteria)
        if provider == "postgresql":
            with pytest.raises(NotImplementedError, match=f"on `{name}`"):
                query.all()
        else:
            assert [item.id for item in query.all().items] == [tariff.id]


@pytest.mark.usefixtures("db", "compares_collections")
@pytest.mark.parametrize(
    ("aggregate_cls", "name", "one", "two"),
    [(Tariff, "counts", {"k": 1}, {"k": 2}), (Ledger, "history", ["a"], ["b"])],
    ids=["dict", "required-optional-list"],
)
def test_a_filter_and_its_negation_leave_out_a_none_row_stored_as_json_null(
    test_domain, aggregate_cls, name, one, two
):
    provider = _provider(test_domain)
    if provider == "postgresql":
        pytest.skip("PostgreSQL stores no compared field as JSON `null`")
    if provider == "mssql" and aggregate_cls is Ledger:
        pytest.skip("SQL Server refuses `None` in a required list field")
    repo = test_domain.repository_for(aggregate_cls)
    labels = {}
    for label, value in (("one", one), ("two", two), ("none", None)):
        item = aggregate_cls(**{name: value})
        repo.add(item)
        labels[item.id] = label

    def matched(query):
        return {labels[item.id] for item in query.all().items}

    query = repo._dao.query
    for criteria, expected in (
        ({name: one}, {"one"}),
        ({f"{name}__in": [one]}, {"one"}),
        ({f"{name}__in": [None, one]}, {"one"}),
        ({f"{name}__in": [None]}, set()),
        ({f"{name}__in": []}, set()),
    ):
        rest = {"one", "two"} - expected
        assert matched(query.filter(**criteria)) == expected
        assert matched(query.exclude(**criteria)) == rest
        assert matched(query.filter(~Q(**criteria))) == rest


@pytest.mark.usefixtures("db")
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("tags", ["a"]),
        ("marks", {"a"}),
        ("notes", ["a"]),
        ("points", [Point(x=1, y=2)]),
    ],
)
@pytest.mark.parametrize("lookup", ["exact", "in"])
def test_elasticsearch_refuses_the_filter(test_domain, name, value, lookup):
    if _provider(test_domain) != "elasticsearch":
        pytest.skip("Only Elasticsearch refuses every list and set field")
    dao = test_domain.repository_for(Article)._dao
    dao.save(Article(**{name: value}))
    criteria = {f"{name}__{lookup}": [value] if lookup == "in" else value}
    message = f"`{lookup}` on `{name}`"

    with pytest.raises(NotImplementedError, match=message):
        dao.query.filter(**criteria).all()
    with pytest.raises(NotImplementedError, match=message):
        dao.query.filter(~Q(**criteria)).all()
    with pytest.raises(NotImplementedError, match=message):
        dao.count(Q(**criteria))
    with pytest.raises(NotImplementedError, match=message):
        dao.query.filter(**criteria).delete()
    assert dao.query.all().total == 1
