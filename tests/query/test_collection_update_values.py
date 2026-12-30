"""An ``exact`` filter finds the row after ``update_all()`` or ``claim()`` writes a list or a set field."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, NamedTuple

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.utils.query import Q


class Point(ValueObject):
    x: int
    y: int


class TagGroup(ValueObject):
    names: set[str]


class Route(NamedTuple):
    start: str
    end: str


def dump_route(route: Route) -> list[Any]:
    return [route.end, route.start]


def read_route(value: list[str]) -> Route:
    return Route(start=value[1], end=value[0])


class Color(Enum):
    RED = "red"
    BLUE = "blue"


class Keyword:
    """Text that equals the same text in another case."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Keyword) and self.text.lower() == other.text.lower()

    def __hash__(self) -> int:
        return hash(self.text.lower())


def dump_keyword(keyword: Keyword) -> str:
    return keyword.text


@dataclass(frozen=True)
class Score:
    points: float
    judge: str = ""


def read_score(value: Any) -> Score:
    return Score(value["points"] if isinstance(value, dict) else value)


def dump_score(score: Score) -> dict[str, Any]:
    return {"points": score.points}


type ScoreDocument = Annotated[
    Score, field(converter=read_score, serializer=dump_score)
]

type KeywordText = Annotated[Keyword, field(converter=Keyword, serializer=dump_keyword)]


class Article(Aggregate):
    name: str
    lines: list[str] = field(default_factory=list)
    marks: set[str] = field(default_factory=set)
    labels: set[str] | None = None
    alarms: set[time] = field(default_factory=set)
    colors: set[Color] = field(default_factory=set)
    editors: set[uuid.UUID] = field(default_factory=set)
    reviews: set[datetime] = field(default_factory=set)
    keywords: set[KeywordText] = field(default_factory=set)
    corners: set[Point] = field(default_factory=set)
    prices: set[Decimal] = field(default_factory=set)
    scores: set[ScoreDocument] = field(default_factory=set)
    tags: TagGroup | None = None
    route: Route | None = field(
        converter=read_route, serializer=dump_route, default=None
    )


@pytest.fixture
def dao(test_domain):
    test_domain.register(Point)
    test_domain.register(TagGroup)
    test_domain.register(Article)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Article)
    repo.add(Article(name="a", tags=TagGroup(names={"z"})))
    repo.add(Article(name="other", tags=TagGroup(names={"z"})))
    return repo._dao


SEVEN, NINE = time(7), time(9)
NEAR, FAR = Point(x=1, y=5), Point(x=2, y=0)
RED, BLUE = Color.RED, Color.BLUE
ANN = uuid.UUID("0b1f6a52-6a0e-4c0e-9f0b-1d2c3b4a5968")
BOB = uuid.UUID("f49d2538-b974-4440-b85e-6495be903f76")
NEW_YEAR = datetime(2024, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("name", "written", "target"),
    [
        pytest.param("marks", ["b", "a", "b"], {"a", "b"}, id="list"),
        pytest.param("marks", ("b", "a", "b"), {"a", "b"}, id="tuple"),
        pytest.param("labels", ["b", "a", "b"], {"a", "b"}, id="optional-set"),
        pytest.param(
            "alarms",
            ["09:00:00", "07:00:00", "09:00:00"],
            {SEVEN, NINE},
            id="time-text",
        ),
        pytest.param("alarms", [NINE, SEVEN, NINE], {SEVEN, NINE}, id="times"),
        pytest.param(
            "alarms", [NINE, "07:00:00", "09:00:00"], {SEVEN, NINE}, id="mixed-times"
        ),
        pytest.param("corners", [FAR, NEAR, FAR], {NEAR, FAR}, id="value-objects"),
        pytest.param(
            "prices",
            [Decimal("1.0"), Decimal("1.00")],
            {Decimal("1.0")},
            id="equal-items",
        ),
        pytest.param(
            "keywords",
            [Keyword("Ddd"), Keyword("DDD")],
            {Keyword("Ddd")},
            id="serialized-equal-items",
        ),
        pytest.param(
            "scores",
            [Score(1.0, "Ann"), Score(1.0, "Bob")],
            {Score(1.0)},
            id="items-with-equal-documents",
        ),
        pytest.param("colors", [RED, "red", BLUE], {RED, BLUE}, id="enum-list"),
        pytest.param("colors", {RED, "red", BLUE}, {RED, BLUE}, id="enum-set"),
        pytest.param(
            "colors", frozenset({RED, "red", BLUE}), {RED, BLUE}, id="enum-frozenset"
        ),
        pytest.param("editors", [BOB, ANN, str(ANN)], {ANN, BOB}, id="uuid-list"),
        pytest.param(
            "reviews",
            ["2024-01-01T05:00:00+05:00", NEW_YEAR],
            {NEW_YEAR},
            id="datetime-text",
        ),
        pytest.param("tags__names", ["b", "a", "b"], {"a", "b"}, id="value-object-set"),
        pytest.param("lines", ("b", "a", "b"), ["b", "a", "b"], id="tuple-for-list"),
    ],
)
def test_an_exact_filter_finds_the_updated_row(dao, name, written, target):
    assert dao.update_all(Q(name="a"), {name: written}) == 1

    found = dao.query.filter(**{name: target}).all().items

    assert [article.name for article in found] == ["a"]


@pytest.mark.parametrize("collection", [list, tuple])
@pytest.mark.parametrize("lookup", ["exact", "in"])
def test_a_filter_with_the_written_items_finds_the_row(dao, collection, lookup):
    written = collection([Keyword("Ddd"), Keyword("DDD")])
    assert dao.update_all(Q(name="a"), {"keywords": written}) == 1

    target = [None, written] if lookup == "in" else written
    found = dao.query.filter(**{f"keywords__{lookup}": target}).all().items

    assert [article.name for article in found] == ["a"]


def test_a_filter_drops_items_that_serialize_to_equal_documents(dao, test_domain):
    repo = test_domain.repository_for(Article)
    repo.add(Article(name="scored", scores={Score(1.0)}))

    written = [Score(1.0, "Ann"), Score(1.0, "Bob")]
    [article] = dao.query.filter(scores=written).all().items

    assert article.name == "scored"
    assert article.scores == {Score(1.0)}


def test_a_list_field_keeps_order_and_repeated_items(dao):
    assert dao.update_all(Q(name="a"), {"lines": ["b", "a", "b"]}) == 1

    [article] = dao.query.filter(lines=["b", "a", "b"]).all().items
    assert article.name == "a"
    assert article.lines == ["b", "a", "b"]
    assert dao.query.filter(lines=["a", "b"]).all().items == []


def test_a_tuple_subclass_with_a_serializer_is_one_value(dao):
    assert dao.update_all(Q(name="a"), {"route": Route("home", "work")}) == 1

    [article] = dao.query.filter(name="a").all().items
    assert article.route == Route("home", "work")


@pytest.mark.parametrize("collection", [list, set])
@pytest.mark.parametrize("points", [float("nan"), object()])
def test_a_set_refuses_an_item_whose_serialized_form_json_cannot_hold(
    dao, collection, points
):
    written = collection([Score(points), Score(1.0)])

    with pytest.raises(IncorrectUsageError, match="does not fit its return annotation"):
        dao.update_all(Q(name="a"), {"scores": written, "marks": ["a"]})

    [article] = dao.query.filter(name="a").all().items
    assert article.scores == set()
    assert article.marks == set()


def test_a_claim_writes_a_list_given_for_a_set_field_as_a_set(dao):
    [claimed] = dao.claim(Q(name="a"), {"marks": ["b", "a", "b"]}, limit=1)

    assert claimed.marks == {"a", "b"}
    found = dao.query.filter(marks={"a", "b"}).all().items
    assert [article.name for article in found] == ["a"]
