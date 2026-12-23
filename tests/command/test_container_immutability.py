"""A command's list, dict and set field values refuse every in-place change."""

import copy
import pickle
from typing import Any

import pytest

from protean import Aggregate, Command, handle
from protean.core.command_handler import BaseCommandHandler
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, field
from tests.support.read_only_containers import (
    DICT_VALUE,
    FIELD_CHANGES,
    LIST_VALUE,
    SET_VALUE,
    assert_change_refused,
)

MESSAGE = "Event/Command Objects are immutable and cannot be modified once created"

# The command each handler call received.
received: list[Any] = []


class Person(Aggregate):
    prefs: dict[str, Any] = field(default_factory=dict)


class Tag(Command, part_of=Person):
    person_id: Identifier(identifier=True)
    tags: list[str] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    labels: set[str] = field(default_factory=set)


class ChangePrefs(Command, part_of=Person):
    prefs: dict[str, Any] = field(default_factory=dict)


class TagHandler(BaseCommandHandler):
    @handle(Tag)
    def tag(self, command: Tag) -> None:
        received.append(command)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    received.clear()
    test_domain.register(Person)
    test_domain.register(Tag, part_of=Person)
    test_domain.register(ChangePrefs, part_of=Person)
    test_domain.register(TagHandler, part_of=Person)
    test_domain.init(traverse=False)


def _tag() -> Tag:
    return Tag(
        person_id="p-1",
        tags=list(LIST_VALUE),
        attrs=dict(DICT_VALUE),
        labels=set(SET_VALUE),
    )


@pytest.mark.parametrize("field_name, change_name, change", FIELD_CHANGES)
def test_an_in_place_change_raises_as_assignment_does(field_name, change_name, change):
    assert_change_refused(_tag(), field_name, change)


def test_a_nested_value_refuses_a_change():
    command = ChangePrefs(prefs={"email": {"daily": False, "days": ["mon"]}})

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        command.prefs["email"]["daily"] = True
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        command.prefs["email"]["days"].append("tue")

    assert command.prefs == {"email": {"daily": False, "days": ["mon"]}}


def test_a_nested_dict_changes_on_the_aggregate_only():
    command = ChangePrefs(prefs={"email": {"daily": False}})
    person = Person()

    person.prefs = command.prefs
    person.prefs["email"]["daily"] = True

    assert person.prefs == {"email": {"daily": True}}
    assert command.prefs == {"email": {"daily": False}}


def test_reads_and_the_payload_match_the_built_ins():
    command = _tag()

    assert isinstance(command.tags, list)
    assert isinstance(command.attrs, dict)
    assert isinstance(command.labels, set)
    assert command.payload == {
        "person_id": "p-1",
        "tags": ["a", "b"],
        "attrs": {"a": 1, "b": 2},
        "labels": ["a", "b"],
    }


@pytest.mark.parametrize(
    "make_copy",
    [
        copy.copy,
        copy.deepcopy,
        lambda c: c.model_copy(),
        lambda c: pickle.loads(pickle.dumps(c)),
    ],
    ids=["copy", "deepcopy", "model_copy", "pickle"],
)
def test_a_copy_compares_equal_and_refuses_changes(make_copy):
    command = _tag()

    copied = make_copy(command)

    assert copied == command
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.attrs["c"] = 3
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        copied.labels.add("x")


def test_the_handler_receives_a_command_that_refuses_changes(test_domain):
    test_domain.process(_tag(), asynchronous=False)

    assert len(received) == 1
    handled = received[0]
    assert handled.tags == LIST_VALUE
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        handled.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        handled.attrs["c"] = 3


def test_model_construct_builds_a_command_that_refuses_changes():
    command = Tag.model_construct(person_id="p-1", tags=["a"])

    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        command.tags.append("x")
    with pytest.raises(IncorrectUsageError, match=MESSAGE):
        command.tags = []

    assert command.tags == ["a"]
