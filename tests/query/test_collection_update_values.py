"""An ``exact`` filter finds the row after ``update_all()`` or ``claim()`` writes a list or a set field."""

from datetime import time
from typing import Any, NamedTuple

import pytest

from protean import Aggregate, ValueObject
from protean.fields import Custom, field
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


class Article(Aggregate):
    name: str
    lines: list[str] = field(default_factory=list)
    marks: set[str] = field(default_factory=set)
    labels: set[str] | None = None
    alarms: set[time] = field(default_factory=set)
    corners = Custom(frozenset[Point])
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
        pytest.param(
            "corners", [FAR, NEAR, FAR], frozenset({NEAR, FAR}), id="custom-set"
        ),
        pytest.param("tags__names", ["b", "a", "b"], {"a", "b"}, id="value-object-set"),
        pytest.param("lines", ("b", "a", "b"), ["b", "a", "b"], id="tuple-for-list"),
    ],
)
def test_an_exact_filter_finds_the_updated_row(dao, name, written, target):
    assert dao.update_all(Q(name="a"), {name: written}) == 1

    found = dao.query.filter(**{name: target}).all().items

    assert [article.name for article in found] == ["a"]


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


def test_a_claim_writes_a_list_given_for_a_set_field_as_a_set(dao):
    [claimed] = dao.claim(Q(name="a"), {"marks": ["b", "a", "b"]}, limit=1)

    assert claimed.marks == {"a", "b"}
    found = dao.query.filter(marks={"a", "b"}).all().items
    assert [article.name for article in found] == ["a"]
