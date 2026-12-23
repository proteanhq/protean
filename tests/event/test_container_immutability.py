"""An event's list, dict and set field values refuse every in-place change."""

import copy
import pickle
from typing import Any

import pytest

from protean import Aggregate, Event
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, field
from protean.utils.eventing import Message
from tests.support.read_only_containers import (
    DICT_VALUE,
    FIELD_CHANGES,
    LIST_VALUE,
    SET_VALUE,
    assert_change_refused,
)

MESSAGE = "Event/Command Objects are immutable and cannot be modified once created"


class Person(Aggregate):
    prefs: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)


class Tagged(Event, part_of=Person):
    person_id: Identifier()
    tags: list[str] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    labels: set[str] = field(default_factory=set)


class PrefsChanged(Event, part_of=Person):
    prefs: dict[str, Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(Tagged, part_of=Person)
    test_domain.register(PrefsChanged, part_of=Person)
    test_domain.init(traverse=False)


def _tagged() -> Tagged:
    return Tagged(
        person_id="p-1",
        tags=list(LIST_VALUE),
        attrs=dict(DICT_VALUE),
        labels=set(SET_VALUE),
    )


@pytest.mark.parametrize("field_name, change_name, change", FIELD_CHANGES)
def test_an_in_place_change_raises_as_assignment_does(field_name, change_name, change):
    assert_change_refused(_tagged(), field_name, change)


def test_an_augmented_assignment_through_the_event_raises():
    event = _tagged()

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        event.tags += ["x"]

    assert event.tags == LIST_VALUE


def test_a_nested_value_refuses_a_change():
    event = PrefsChanged(prefs={"email": {"daily": False, "days": ["mon"]}})

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        event.prefs["email"]["daily"] = True
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        event.prefs["email"]["days"].append("tue")

    assert event.prefs == {"email": {"daily": False, "days": ["mon"]}}


def test_a_nested_dict_changes_on_the_aggregate_only():
    event = PrefsChanged(prefs={"email": {"daily": False}})
    person = Person()

    person.prefs = event.prefs
    person.prefs["email"]["daily"] = True

    assert person.prefs == {"email": {"daily": True}}
    assert event.prefs == {"email": {"daily": False}}


def test_a_list_and_a_set_stay_changeable_on_the_aggregate():
    event = _tagged()
    person = Person()

    person.tags = event.tags
    person.labels = event.labels
    person.tags.append("x")
    person.labels.add("x")

    assert person.tags == ["a", "b", "x"]
    assert person.labels == {"a", "b", "x"}
    assert event.tags == LIST_VALUE
    assert event.labels == SET_VALUE


def test_reads_and_the_payload_match_the_built_ins():
    event = _tagged()

    assert isinstance(event.tags, list)
    assert isinstance(event.attrs, dict)
    assert isinstance(event.labels, set)
    assert event.payload == {
        "person_id": "p-1",
        "tags": ["a", "b"],
        "attrs": {"a": 1, "b": 2},
        "labels": ["a", "b"],
    }
    assert event.to_dict()["tags"] == ["a", "b"]


@pytest.mark.parametrize(
    "make_copy",
    [
        copy.copy,
        copy.deepcopy,
        lambda event: event.model_copy(),
        lambda event: event.model_copy(deep=True),
        lambda event: pickle.loads(pickle.dumps(event)),
    ],
    ids=["copy", "deepcopy", "model_copy", "model_copy-deep", "pickle"],
)
def test_a_copy_compares_equal_and_refuses_changes(make_copy):
    event = _tagged()

    copied = make_copy(event)

    assert copied == event
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.attrs["c"] = 3
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.labels.add("x")


def test_an_updated_value_from_model_copy_refuses_changes():
    event = PrefsChanged(prefs={})

    updated = event.model_copy(update={"prefs": {"email": {"daily": False}}})

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        updated.prefs["email"]["daily"] = True


def test_model_construct_builds_an_event_that_refuses_changes():
    event = Tagged.model_construct(person_id="p-1", tags=["a"])

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        event.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        event.tags = []

    assert event.tags == ["a"]


def test_pickled_metadata_names_only_built_in_containers():
    """An outbox row stores this pickle, and a worker on an earlier version loads it."""
    metadata = _tagged()._metadata.model_copy(
        update={"extensions": {"tenant": {"ids": ["t-1"]}}}
    )

    pickled = pickle.dumps(metadata)
    loaded = pickle.loads(pickled)

    assert b"protean.fields" not in pickled
    assert loaded.extensions == {"tenant": {"ids": ["t-1"]}}
    with pytest.raises(IncorrectUsageError):
        loaded.extensions["tenant"]["ids"].append("t-2")


def test_the_metadata_extensions_refuse_a_change():
    event = _tagged()

    with pytest.raises(IncorrectUsageError):
        event._metadata.extensions["k"] = "v"


def test_an_event_read_back_from_the_store_refuses_changes(test_domain):
    event = _tagged()
    stored = Message.from_domain_object(event)

    loaded = stored.to_domain_object()

    assert loaded.tags == LIST_VALUE
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        loaded.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        loaded.labels.add("x")
