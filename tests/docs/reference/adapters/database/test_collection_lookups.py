"""The database adapters page: lookups on list, set and dict fields."""

import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.utils.query import F


class Ticket(Aggregate):
    title: str
    marks: int = 0
    tags: list[str] = field(default_factory=list)
    watchers: set[str] = field(default_factory=set)


@pytest.fixture
def repo(test_domain):
    test_domain.register(Ticket)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Ticket)
    repo.add(Ticket(title="Refund", tags=["paid", "urgent"], watchers={"asha", "ravi"}))
    repo.add(Ticket(title="Return", tags=["urgent", "paid"]))
    repo.add(Ticket(title="Reminder", tags=["urgent"]))
    repo.add(Ticket(title="Question"))
    return repo


def titles(repo, **criteria):
    return {ticket.title for ticket in repo.query.filter(**criteria).all()}


@pytest.mark.parametrize(
    "criteria, expected",
    [
        ({"tags": ["paid", "urgent"]}, {"Refund"}),
        ({"tags__in": [["urgent", "paid"], []]}, {"Return", "Question"}),
        ({"tags": []}, {"Question"}),
        ({"tags": ["paid", "paid", "urgent"]}, set()),
        ({"watchers": ["ravi", "asha", "asha"]}, {"Refund"}),
        ({"tags__contains": ["paid", "urgent"]}, {"Refund", "Return"}),
        ({"tags__contains": ("paid", "urgent")}, {"Refund", "Return"}),
        ({"tags__any": "paid"}, {"Refund", "Return"}),
        ({"tags__overlap": ["paid", "late"]}, {"Refund", "Return"}),
    ],
)
def test_a_lookup_compares_the_collection_or_its_items(repo, criteria, expected):
    assert titles(repo, **criteria) == expected


@pytest.mark.parametrize(
    "criteria",
    [
        pytest.param({"tags": "paid"}, id="exact takes a collection"),
        pytest.param({"tags__in": ["paid", "urgent"]}, id="in takes collections"),
        pytest.param({"tags__contains": "paid"}, id="contains takes a list"),
        pytest.param({"tags__contains": []}, id="contains an empty list"),
        pytest.param({"tags__contains": [["paid"]]}, id="contains a nested list"),
        pytest.param({"tags__contains": [None]}, id="contains None"),
        pytest.param({"title__contains": ["Ref"]}, id="contains on a string field"),
        pytest.param({"marks__in": [F("marks")]}, id="F inside a list"),
    ],
)
def test_a_lookup_refuses_a_value_of_the_wrong_shape(repo, criteria):
    with pytest.raises(IncorrectUsageError):
        titles(repo, **criteria)
