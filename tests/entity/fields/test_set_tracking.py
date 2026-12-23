"""An in-place change to a set field is an assignment to the field."""

import copy
import json
import pickle
from typing import Any
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import HasMany, Identifier, List, String, field


class Person(Aggregate):
    marks: set[str] = field(default_factory=set)
    rows = List()


class PersonMarked(Event, part_of=Person):
    marks: set[str] = field(default_factory=set)


class Tray(BaseValueObject):
    rows = List()


class Capped(Aggregate):
    marks: set[str] = field(default_factory=set, max_length=2)


class Frozen(Aggregate):
    marks: set[str] = field(default_factory=set, frozen=True)


class Guarded(Aggregate):
    marks: set[str] = field(default_factory=set)

    @invariant.post
    def refuses_x(self):
        if "x" in self.marks:
            raise ValidationError({"marks": ["x is not allowed"]})


CHECKS: list[int] = []


class Counted(Aggregate):
    marks: set[str] = field(default_factory=set)

    @invariant.post
    def counts_a_check(self):
        CHECKS.append(1)


class Shelf(Aggregate):
    books = HasMany("Book")

    @invariant.post
    def refuses_x(self):
        if any("x" in book.marks for book in self.books):
            raise ValidationError({"marks": ["x is not allowed"]})


class Book(Entity):
    marks: set[str] = field(default_factory=set)


class BoardOpened(Event, part_of="Board"):
    board_id: Identifier(required=True)


class CardPinned(Event, part_of="Board"):
    board_id: Identifier(required=True)
    card: String(required=True)


class Board(Aggregate, event_sourced=True):
    board_id: Identifier(identifier=True)
    cards: set[str] = field(default_factory=set)

    def pin(self, card: str) -> None:
        self.raise_(CardPinned(board_id=self.board_id, card=card))

    @apply
    def opened(self, event: BoardOpened) -> None:
        self.board_id = event.board_id
        self.cards = set()

    @apply
    def pinned(self, event: CardPinned) -> None:
        self.cards.add(event.card)


@pytest.fixture(autouse=True)
def register(test_domain):
    CHECKS.clear()
    for element in (
        Person,
        PersonMarked,
        Tray,
        Capped,
        Frozen,
        Guarded,
        Counted,
        Shelf,
        Board,
        BoardOpened,
        CardPinned,
    ):
        test_domain.register(element)
    test_domain.register(Book, part_of=Shelf)
    test_domain.init(traverse=False)


def _loaded(cls, **values):
    """Build ``cls`` and return it in the state of an entity loaded from a store."""
    entity = cls(**values)
    entity.state_.mark_saved()
    return entity


_CHANGES = {
    "add": lambda c: c.add("z"),
    "remove": lambda c: c.remove("b"),
    "discard": lambda c: c.discard("b"),
    "clear": lambda c: c.clear(),
    "update": lambda c: c.update(iter(["y", "z"]), {"w"}),
    "difference_update": lambda c: c.difference_update(iter(["a"]), {"b"}),
    "intersection_update": lambda c: c.intersection_update(iter(["a", "b"]), {"a"}),
    "symmetric_difference_update": lambda c: c.symmetric_difference_update(
        iter(["a", "z"])
    ),
    "ior": lambda c: c.__ior__({"z"}),
    "iand": lambda c: c.__iand__({"a"}),
    "isub": lambda c: c.__isub__(frozenset({"a"})),
    "ixor": lambda c: c.__ixor__({"a", "z"}),
}


def _or(person):
    person.marks |= {"z"}


def _and(person):
    person.marks &= {"a", "z"}


def _sub(person):
    person.marks -= {"a"}


def _xor(person):
    person.marks ^= {"a", "z"}


_STATEMENTS = [
    pytest.param(_or, {"a", "b", "z"}, id="or"),
    pytest.param(_and, {"a"}, id="and"),
    pytest.param(_sub, {"b"}, id="sub"),
    pytest.param(_xor, {"b", "z"}, id="xor"),
]


class TestEveryChangingMethodIsTracked:
    @pytest.mark.parametrize("change", _CHANGES.values(), ids=_CHANGES)
    def test_method(self, change):
        person = _loaded(Person, marks={"a", "b", "c"})
        expected = {"a", "b", "c"}

        assert change(person.marks) == change(expected)
        assert person.state_.is_changed is True
        assert person.marks == expected
        assert expected != {"a", "b", "c"}

    def test_pop(self):
        person = _loaded(Person, marks={"a", "b", "c"})

        item = person.marks.pop()

        assert item in {"a", "b", "c"}
        assert person.marks == {"a", "b", "c"} - {item}
        assert person.state_.is_changed is True

    @pytest.mark.parametrize(("statement", "expected"), _STATEMENTS)
    def test_augmented_assignment_keeps_the_set_and_checks_once(
        self, statement, expected
    ):
        counted = _loaded(Counted, marks={"a", "b"})
        marks = counted.marks
        CHECKS.clear()

        statement(counted)

        assert counted.marks is marks
        assert counted.marks == expected
        assert counted.state_.is_changed is True
        assert len(CHECKS) == 1

    def test_a_save_stores_the_change(self, test_domain):
        people = test_domain.repository_for(Person)
        person = Person(marks={"a"})
        people.add(person)

        loaded = people.get(person.id)
        loaded.marks.add("b")
        people.add(loaded)

        assert people.get(person.id).marks == {"a", "b"}

    def test_a_held_reference_stays_live(self):
        person = _loaded(Person, marks={"a"})
        marks = person.marks

        marks.add("b")
        marks.add("c")

        assert person.marks is marks
        assert person.marks == {"a", "b", "c"}
        assert person.state_.is_changed is True

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(lambda s: s.update(s), id="update"),
            pytest.param(lambda s: s.intersection_update(s), id="intersection"),
            pytest.param(lambda s: s.difference_update(s), id="difference"),
            pytest.param(lambda s: s.symmetric_difference_update(s), id="symmetric"),
        ],
    )
    def test_the_set_as_its_own_argument(self, change):
        person = _loaded(Person, marks={"a", "b"})
        expected = {"a", "b"}

        change(person.marks)
        change(expected)

        assert person.marks == expected
        assert person.state_.is_changed is True


class TestNestedSets:
    def test_a_set_in_an_untyped_list_marks_the_entity_changed(self):
        person = _loaded(Person, rows=[{"a"}])
        nested = person.rows[0]

        nested.add("b")

        assert person.rows == [{"a", "b"}]
        assert person.rows[0] is nested
        assert person.state_.is_changed is True

    def test_augmented_assignment_on_a_nested_set_keeps_it_live(self):
        person = _loaded(Person, rows=[{"a"}])
        nested = person.rows[0]

        person.rows[0] |= {"b"}
        nested.add("c")

        assert person.rows == [{"a", "b", "c"}]
        assert person.rows[0] is nested
        assert person.state_.is_changed is True

    def test_a_popped_set_is_detached(self):
        person = _loaded(Person, rows=[{"a"}])

        taken = person.rows.pop()
        person.state_.mark_saved()
        taken.add("b")

        assert taken == {"a", "b"}
        assert person.rows == []
        assert person.state_.is_changed is False

    def test_a_value_object_built_from_the_list_holds_a_read_only_set(self):
        person = _loaded(Person, rows=[{"a"}])

        tray = Tray(rows=person.rows)
        person.rows[0].add("b")

        assert tray.rows == [{"a"}]
        with pytest.raises(IncorrectUsageError):
            tray.rows[0].add("c")
        assert tray.rows == [{"a"}]


class TestFailedChange:
    def test_max_length_refuses_the_change(self):
        capped = _loaded(Capped, marks={"a", "b"})

        with pytest.raises(ValidationError) as exc:
            capped.marks.add("c")

        assert list(exc.value.messages) == ["marks"]
        assert capped.marks == {"a", "b"}
        assert capped.state_.is_changed is False

    def test_the_item_type_refuses_the_change(self):
        person = _loaded(Person, marks={"a"})

        with pytest.raises(ValidationError):
            person.marks.add(("not", "text"))

        assert person.marks == {"a"}

    def test_post_invariant_refuses_the_change(self):
        guarded = _loaded(Guarded, marks={"a"})
        marks = guarded.marks

        with pytest.raises(ValidationError) as exc:
            guarded.marks.add("x")

        assert exc.value.messages == {"marks": ["x is not allowed"]}
        assert guarded.marks is marks
        assert guarded.marks == {"a"}
        assert guarded.state_.is_changed is False

        marks.add("b")

        assert guarded.marks == {"a", "b"}
        assert guarded.state_.is_changed is True

    def test_a_refused_change_on_a_child_changes_nothing(self):
        shelf = Shelf(books=[Book(marks={"a"})])
        book = shelf.books[0]
        book.state_.mark_saved()

        with pytest.raises(ValidationError):
            book.marks.add("x")

        assert book.marks == {"a"}
        assert book.state_.is_changed is False

    @pytest.mark.parametrize("item", ["b", "a"], ids=["new", "held"])
    def test_frozen_field_refuses_the_change(self, item):
        frozen = _loaded(Frozen, marks={"a"})

        with pytest.raises(ValidationError) as exc:
            frozen.marks.add(item)

        assert exc.value.messages == {"marks": ["is frozen and cannot be changed"]}
        assert frozen.marks == {"a"}
        assert frozen.state_.is_changed is False

    def test_a_missing_item_raises_key_error(self):
        person = _loaded(Person, marks={"a"})

        with pytest.raises(KeyError):
            person.marks.remove("z")

        assert person.marks == {"a"}
        assert person.state_.is_changed is False

    def test_pop_on_an_empty_set_raises_key_error(self):
        person = _loaded(Person)

        with pytest.raises(KeyError, match="pop from an empty set"):
            person.marks.pop()

        assert person.state_.is_changed is False

    @pytest.mark.parametrize(
        "operator", ["__ior__", "__iand__", "__isub__", "__ixor__"]
    )
    def test_an_operator_refuses_an_operand_that_is_not_a_set(self, operator):
        person = _loaded(Person, marks={"a"})

        assert getattr(person.marks, operator)(["b"]) is NotImplemented
        with pytest.raises(TypeError):
            person.marks |= ["b"]

        assert person.marks == {"a"}
        assert person.state_.is_changed is False


class TestAtomicChange:
    def test_invariant_waits_for_the_end_of_the_block(self):
        guarded = _loaded(Guarded, marks={"a"})

        with atomic_change(guarded):
            guarded.marks.add("x")
            guarded.marks.remove("x")

        assert guarded.marks == {"a"}
        assert guarded.state_.is_changed is True

    def test_failed_block_restores_the_set_and_keeps_it_tracked(self):
        guarded = _loaded(Guarded, marks={"a"})
        marks = guarded.marks

        with pytest.raises(ValidationError):
            with atomic_change(guarded):
                guarded.marks.add("b")
                guarded.marks.add("x")

        assert guarded.marks == {"a"}
        assert guarded.state_.is_changed is False

        marks.add("c")

        assert guarded.marks is marks
        assert guarded.marks == {"a", "c"}
        assert guarded.state_.is_changed is True


class TestDetachedSets:
    def test_the_old_set_is_detached_after_an_assignment(self):
        person = _loaded(Person, marks={"z"})
        old = person.marks

        person.marks = {"a"}
        person.state_.mark_saved()
        old |= {"b"}

        assert person.marks == {"a"}
        assert old == {"z", "b"}
        assert person.state_.is_changed is False

    def test_a_set_assigned_from_an_event_is_a_copy(self):
        event = PersonMarked(marks={"a"})
        person = _loaded(Person)
        person.marks = event.marks
        person.state_.mark_saved()

        person.marks.add("b")

        assert person.marks == {"a", "b"}
        assert person.state_.is_changed is True
        assert event.marks == {"a"}

    @pytest.mark.parametrize(
        "copied",
        [
            pytest.param(copy.copy, id="copy"),
            pytest.param(copy.deepcopy, id="deepcopy"),
            pytest.param(lambda p: p.model_copy(), id="model_copy"),
            pytest.param(lambda p: pickle.loads(pickle.dumps(p)), id="pickle"),
        ],
    )
    def test_a_copied_entity_holds_its_own_set(self, copied):
        first = _loaded(Person, marks={"a"})

        second = copied(first)
        second.marks.add("b")

        assert first.marks == {"a"}
        assert second.marks == {"a", "b"}
        assert second.state_.is_changed is True


class TestSerialization:
    def test_the_set_compares_and_prints_as_a_built_in(self):
        person = Person(marks={"a"})

        assert isinstance(person.marks, set)
        assert person.marks == {"a"}
        assert repr(person.marks) == repr({"a"})

    @pytest.mark.parametrize(
        "copied",
        [
            pytest.param(copy.copy, id="copy"),
            pytest.param(copy.deepcopy, id="deepcopy"),
            pytest.param(lambda s: pickle.loads(pickle.dumps(s)), id="pickle"),
        ],
    )
    def test_a_copy_of_the_set_is_a_built_in(self, copied):
        person = _loaded(Person, marks={"a"})

        marks = copied(person.marks)
        marks.add("b")

        assert type(marks) is set
        assert marks == {"a", "b"}
        assert person.marks == {"a"}
        assert person.state_.is_changed is False

    def test_to_dict_writes_a_sorted_list(self):
        data = Person(marks={"b", "a"}).to_dict()

        assert data["marks"] == ["a", "b"]
        assert json.loads(json.dumps(data))["marks"] == ["a", "b"]

    def test_building_an_entity_does_not_mark_it_changed(self):
        assert Person(marks={"a"}).state_.is_changed is False


class TestEventSourcedAggregate:
    def test_a_change_outside_apply_raises(self):
        board = Board(board_id=str(uuid4()), cards={"a"})

        with pytest.raises(IncorrectUsageError):
            board.cards.add("b")

        assert board.cards == {"a"}

    def test_a_change_inside_apply_works_live_and_on_replay(self):
        board_id = str(uuid4())
        board = Board._create_new(board_id=board_id)
        board.raise_(BoardOpened(board_id=board_id))
        board.pin("a")
        board.pin("b")

        rebuilt: Any = Board.from_events(board._events)

        assert board.cards == {"a", "b"}
        assert rebuilt.cards == {"a", "b"}
