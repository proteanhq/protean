"""A query's list, dict and set field values refuse every in-place change."""

import copy
import pickle
from typing import Any

import pytest

from protean import Aggregate, Projection, Query
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, field
from tests.support.read_only_containers import (
    DICT_VALUE,
    FIELD_CHANGES,
    LIST_VALUE,
    SET_VALUE,
    assert_change_refused,
)

MESSAGE = "Query objects are immutable and cannot be modified once created"


class PersonView(Projection):
    person_id: Identifier(identifier=True)


class Person(Aggregate):
    prefs: dict[str, Any] = field(default_factory=dict)


class FindPeople(Query, part_of=PersonView):
    tags: list[str] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    labels: set[str] = field(default_factory=set)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(PersonView)
    test_domain.register(Person)
    test_domain.register(FindPeople, part_of=PersonView)
    test_domain.init(traverse=False)


def _find() -> FindPeople:
    return FindPeople(
        tags=list(LIST_VALUE), attrs=dict(DICT_VALUE), labels=set(SET_VALUE)
    )


@pytest.mark.parametrize("field_name, change_name, change", FIELD_CHANGES)
def test_an_in_place_change_raises_as_assignment_does(field_name, change_name, change):
    assert_change_refused(_find(), field_name, change)


def test_a_nested_value_refuses_a_change():
    query = FindPeople(attrs={"filter": {"days": ["mon"]}})

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        query.attrs["filter"]["days"].append("tue")

    assert query.attrs == {"filter": {"days": ["mon"]}}


def test_a_nested_dict_changes_on_the_aggregate_only():
    query = FindPeople(attrs={"email": {"daily": False}})
    person = Person()

    person.prefs = query.attrs
    person.prefs["email"]["daily"] = True

    assert person.prefs == {"email": {"daily": True}}
    assert query.attrs == {"email": {"daily": False}}


def test_reads_and_the_payload_match_the_built_ins():
    query = _find()

    assert isinstance(query.tags, list)
    assert isinstance(query.attrs, dict)
    assert isinstance(query.labels, set)
    assert query.payload == {
        "tags": ["a", "b"],
        "attrs": {"a": 1, "b": 2},
        "labels": ["a", "b"],
    }


@pytest.mark.parametrize(
    "make_copy",
    [
        copy.copy,
        copy.deepcopy,
        lambda q: q.model_copy(),
        lambda q: pickle.loads(pickle.dumps(q)),
    ],
    ids=["copy", "deepcopy", "model_copy", "pickle"],
)
def test_a_copy_compares_equal_and_refuses_changes(make_copy):
    query = _find()

    copied = make_copy(query)

    assert copied == query
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.labels.add("x")


def test_model_construct_builds_a_query_that_refuses_changes():
    query = FindPeople.model_construct(tags=["a"])

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        query.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        query.tags = []

    assert query.tags == ["a"]
