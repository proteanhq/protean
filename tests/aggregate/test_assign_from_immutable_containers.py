"""An aggregate field assigned from a value object, event or command holds its own changeable value."""

from typing import Any

import pytest

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.fields import FieldSpec, field


class Contact(Entity, part_of="Person"):
    prefs: dict[str, Any] = field(default_factory=dict)


class Person(Aggregate):
    prefs: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)
    extra: dict[str, Any] | list[Any] | None = None
    contacts: list[Contact] = field(default_factory=list)


class Prefs(ValueObject):
    prefs: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)


class PrefsChanged(Event, part_of=Person):
    prefs: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)


class ChangePrefs(Command, part_of=Person):
    prefs: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(Contact)
    test_domain.register(Prefs)
    test_domain.register(PrefsChanged)
    test_domain.register(ChangePrefs)
    test_domain.init(traverse=False)


SOURCES = [
    pytest.param(Prefs, id="value-object"),
    pytest.param(PrefsChanged, id="event"),
    pytest.param(ChangePrefs, id="command"),
]


def _source(source_cls: type) -> Any:
    return source_cls(
        prefs={"email": {"daily": False, "days": ["mon"]}},
        tags=["a"],
        labels={"a"},
    )


@pytest.mark.parametrize("source_cls", SOURCES)
def test_a_nested_dict_changes_on_the_aggregate_only(source_cls):
    source = _source(source_cls)
    person = Person()

    person.prefs = source.prefs
    person.prefs["email"]["daily"] = True
    person.prefs["email"]["days"].append("tue")

    assert person.prefs == {"email": {"daily": True, "days": ["mon", "tue"]}}
    assert source.prefs == {"email": {"daily": False, "days": ["mon"]}}


@pytest.mark.parametrize("source_cls", SOURCES)
def test_a_list_and_a_set_change_on_the_aggregate_only(source_cls):
    source = _source(source_cls)
    person = Person()

    person.tags = source.tags
    person.labels = source.labels
    person.tags.append("b")
    person.labels.add("b")

    assert (person.tags, person.labels) == (["a", "b"], {"a", "b"})
    assert (source.tags, source.labels) == (["a"], {"a"})


@pytest.mark.parametrize("source_cls", SOURCES)
def test_an_aggregate_built_from_the_values_holds_changeable_ones(source_cls):
    source = _source(source_cls)

    person = Person(prefs=source.prefs, tags=source.tags, labels=source.labels)
    person.prefs["email"]["days"].append("tue")
    person.labels.add("b")

    assert person.prefs["email"]["days"] == ["mon", "tue"]
    assert source.prefs["email"]["days"] == ["mon"]
    assert source.labels == {"a"}


@pytest.mark.parametrize("source_cls", SOURCES)
def test_an_entity_field_assigned_from_the_value_changes_on_the_entity_only(
    source_cls,
):
    source = _source(source_cls)
    person = Person()
    contact = Contact()
    person.contacts.append(contact)

    contact.prefs = source.prefs
    contact.prefs["email"]["daily"] = True

    assert contact.prefs["email"]["daily"] is True
    assert source.prefs["email"]["daily"] is False


def test_a_free_form_json_field_holding_a_nested_dict_changes_on_the_aggregate_only():
    event = _source(PrefsChanged)
    person = Person()

    person.extra = event.prefs
    person.extra["email"]["daily"] = True

    assert person.extra["email"]["daily"] is True
    assert event.prefs["email"]["daily"] is False


def test_a_set_nested_in_an_untyped_list_changes_on_the_aggregate_only(test_domain):
    class Board(Aggregate):
        cells = FieldSpec(list[Any], default=list)

    class Layout(ValueObject):
        cells = FieldSpec(list[Any], default=list)

    test_domain.register(Board)
    test_domain.register(Layout)
    test_domain.init(traverse=False)
    layout = Layout(cells=[{"a"}, {"labels": {"b"}}])
    board = Board()

    board.cells = layout.cells
    board.cells[0].add("x")
    board.cells[1]["labels"].add("y")
    board.cells.append(layout.cells[0])
    board.cells[2].add("z")

    assert board.cells == [{"a", "x"}, {"labels": {"b", "y"}}, {"a", "z"}]
    assert layout.cells == [{"a"}, {"labels": {"b"}}]


@pytest.mark.parametrize("source_cls", SOURCES)
@pytest.mark.parametrize("deep", [False, True])
def test_a_set_put_in_by_model_copy_changes_on_the_aggregate_only(source_cls, deep):
    source = _source(source_cls)

    person = Person().model_copy(update={"labels": source.labels}, deep=deep)
    person.labels.add("b")

    assert person.labels == {"a", "b"}
    assert source.labels == {"a"}
