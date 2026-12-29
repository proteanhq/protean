"""The values ``exact`` and ``in`` accept on a list or set field."""

from typing import Any

import pytest

from protean import Aggregate, DatabaseModel, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Custom, field
from protean.utils.query import F, Q


class Palette(ValueObject):
    colors: list[str]


class Point(ValueObject):
    x: int
    y: int


class Article(Aggregate):
    title: str = "Untitled"
    tags: list[str] = field(default_factory=list)
    marks: set[str] = field(default_factory=set)
    copies: set[str] = field(default_factory=set)
    labels: list[str] = field(default_factory=list)
    corners = Custom(frozenset[Point])
    history: list[Any] | None = None
    palette: Palette | None = None


class ArticleModel(DatabaseModel, part_of=Article, database_type="memory"):
    labels = "label_list"


class Swapped(Aggregate):
    """An aggregate where one field's stored name is another field's name."""

    tags: list[str] = field(default_factory=list)
    label: str | None = None


class SwappedModel(DatabaseModel, part_of=Swapped, database_type="memory"):
    tags = "tag_list"
    label = "tags"


@pytest.fixture
def query(test_domain):
    test_domain.register(Palette)
    test_domain.register(Point)
    test_domain.register(Article)
    test_domain.register(ArticleModel)
    test_domain.init(traverse=False)
    return test_domain.repository_for(Article)._dao.query


@pytest.mark.parametrize(
    ("criteria", "lookup", "name"),
    [
        (Q(tags="a"), "exact", "tags"),
        (Q(tags__exact="a"), "exact", "tags"),
        (Q(tags={"a": 1}), "exact", "tags"),
        (Q(marks="a"), "exact", "marks"),
        (~Q(tags="a"), "exact", "tags"),
        (Q(title="Kit") | (Q(title="Box") & Q(tags="a")), "exact", "tags"),
        (Q(labels="a"), "exact", "labels"),
        (Q(palette__colors="red"), "exact", "palette__colors"),
        (Q(tags__in="a"), "in", "tags"),
        (Q(tags__in=["a", "b"]), "in", "tags"),
        (Q(tags__in=[["a"], "b"]), "in", "tags"),
        (Q(tags__in=[F("marks")]), "in", "tags"),
        (Q(marks__in={"a"}), "in", "marks"),
        (Q(palette__colors__in=["red"]), "in", "palette__colors"),
    ],
)
def test_a_single_item_raises(query, criteria, lookup, name):
    with pytest.raises(IncorrectUsageError) as raised:
        query.filter(criteria).all()

    message = str(raised.value)
    assert f"`{lookup}` on `{name}` compares the whole collection" in message
    assert f"use `{name}__contains` with a one-item list" in message


@pytest.mark.parametrize("criteria", [{"history": 1}, {"history__in": [1]}])
def test_a_single_item_on_a_free_form_list_asks_for_an_item_type(query, criteria):
    with pytest.raises(IncorrectUsageError) as raised:
        query.filter(**criteria).all()

    assert (
        "declare the item type, such as `list[str]`, and use `history__contains` "
        "with a one-item list" in str(raised.value)
    )


@pytest.mark.parametrize("lookup", ["exact", "in"])
def test_a_text_field_still_takes_one_value(query, test_domain, lookup):
    test_domain.repository_for(Article).add(Article(title="Kit"))
    value = ["Kit"] if lookup == "in" else "Kit"

    [article] = query.filter(**{f"title__{lookup}": value}).all().items

    assert article.title == "Kit"


def test_none_matches_no_row_that_holds_a_list(query, test_domain):
    test_domain.repository_for(Article).add(Article(tags=["a"]))

    assert query.filter(tags=None).all().items == []


def test_exact_compares_two_set_fields(query, test_domain):
    repo = test_domain.repository_for(Article)
    repo.add(Article(title="Same", marks={"a"}, copies={"a"}))
    repo.add(Article(title="Other", marks={"a"}, copies={"b"}))

    items = query.filter(marks=F("copies")).all().items

    assert [item.title for item in items] == ["Same"]


@pytest.mark.parametrize(
    "criteria",
    [
        {"labels": ("a", "b")},
        {"labels__in": [("a", "b")]},
        {"palette__colors": ("red", "blue")},
        {"palette__colors__in": (("red", "blue"),)},
    ],
)
def test_a_renamed_field_and_a_value_object_field_compare_whole(
    query, test_domain, criteria
):
    repo = test_domain.repository_for(Article)
    repo.add(
        Article(
            title="Equal",
            labels=["a", "b"],
            palette=Palette(colors=["red", "blue"]),
        )
    )
    repo.add(
        Article(
            title="Reversed",
            labels=["b", "a"],
            palette=Palette(colors=["blue", "red"]),
        )
    )

    items = query.filter(**criteria).all().items

    assert [item.title for item in items] == ["Equal"]


@pytest.mark.parametrize(
    "corners",
    [
        [Point(x=2, y=0), Point(x=1, y=5), Point(x=2, y=0)],
        [{"x": 2, "y": 0}, {"x": 1, "y": 5}, {"x": 2, "y": 0}],
    ],
)
def test_a_custom_set_field_ignores_order_and_repeated_items(
    query, test_domain, corners
):
    repo = test_domain.repository_for(Article)
    repo.add(
        Article(title="Equal", corners=frozenset({Point(x=1, y=5), Point(x=2, y=0)}))
    )
    repo.add(Article(title="Other", corners=frozenset({Point(x=1, y=5)})))

    for criteria in ({"corners": corners}, {"corners__in": [corners]}):
        items = query.filter(**criteria).all().items

        assert [item.title for item in items] == ["Equal"]


@pytest.mark.parametrize("lookup", ["exact", "in"])
@pytest.mark.parametrize("value", [None, F("copies")])
def test_none_and_a_column_reference_pass_the_check(query, lookup, value):
    built = query.filter(**{f"marks__{lookup}": value})

    assert built._criteria == Q(**{f"marks__{lookup}": value})


@pytest.fixture
def swapped_repo(test_domain):
    test_domain.register(Swapped)
    test_domain.register(SwappedModel)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Swapped)
    repo.add(Swapped(tags=["a"], label="red"))
    repo.add(Swapped(tags=["b"], label="blue"))
    return repo


@pytest.mark.parametrize(
    "criteria",
    [
        Q(tags=["a"]),
        Q(tags__in=[["a"]]),
        Q(label="red"),
        Q(label__in=["red"]),
        ~Q(label="blue"),
    ],
)
def test_a_field_name_wins_over_the_stored_name_it_equals(swapped_repo, criteria):
    query = swapped_repo._dao.query.filter(criteria)

    assert [item.label for item in query.all().items] == ["red"]
    assert query.count() == 1


def test_the_check_names_the_field_a_q_key_names(swapped_repo):
    with pytest.raises(IncorrectUsageError, match="`exact` on `tags`"):
        swapped_repo._dao.query.filter(Q(tags="red")).all()


def test_a_stored_name_in_a_q_raises(swapped_repo):
    with pytest.raises(KeyError, match="takes the domain name: `tags`"):
        swapped_repo._dao.query.filter(Q(tag_list=["a"])).all()
