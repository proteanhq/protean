"""An in-place change to a set field is an assignment to the field."""

import copy
import json
import operator
import pickle
import random
import weakref
from enum import Enum
from typing import Any
from uuid import uuid4

import pytest
from pydantic import model_validator

import protean.fields
from protean import Aggregate, Entity, Event
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    HasMany,
    HasOne,
    Identifier,
    List,
    Reference,
    String,
    ValueObject,
    field,
)


class Person(Aggregate):
    marks: set[str] = field(default_factory=set)
    rows = List()


class PersonMarked(Event, part_of=Person):
    marks: set[str] = field(default_factory=set)


class Tray(BaseValueObject):
    rows = List()


class RowsSent(Event, part_of=Person):
    rows = List()


class Colour(Enum):
    RED = "red"
    BLUE = "blue"


def _refuse_x(marks: set[str]) -> None:
    if "x" in marks:
        raise ValueError("x is not allowed")


class Validated(Aggregate):
    marks: set[str] = field(default_factory=set, validators=[_refuse_x])
    colours: set[Colour] = field(default_factory=set)


class ModelValidated(Aggregate):
    marks: set[str] = field(default_factory=set)

    @model_validator(mode="after")
    def refuses_x(self):
        _refuse_x(self.marks)
        return self


class Owner(Aggregate):
    name: String()


class Badge(BaseValueObject):
    code: String()


class Meddled(Aggregate):
    """Its validator assigns the other fields before it refuses a value."""

    marks: set[str] = field(default_factory=set)
    note: String(default="old")
    badge = ValueObject(Badge)
    owner = Reference(Owner)

    @model_validator(mode="after")
    def refuses_after_assigning(self):
        # The assignments below run this validator again, and "new" stops it.
        if self.note != "new":
            for mark, error in (("x", ValueError), ("broken", RuntimeError)):
                if mark in self.marks:
                    self.note = "new"
                    self.badge = Badge(code="new")
                    self.owner = Owner(id="new")
                    raise error(f"{mark} is not allowed")
        return self


class Measured(Aggregate):
    readings: set[float] = field(default_factory=set)

    @invariant.post
    def refuses_nine(self):
        if 9.0 in self.readings:
            raise ValidationError({"readings": ["9 is not allowed"]})


class Tally(Aggregate):
    numbers: set[int] = field(default_factory=set)


class Kept(Aggregate):
    marks: set[str] = field(default_factory=set, min_length=1)


class Capped(Aggregate):
    marks: set[str] = field(default_factory=set, max_length=2)


class Frozen(Aggregate):
    marks: set[str] = field(default_factory=set, frozen=True)


class Guarded(Aggregate):
    marks: set[str] = field(default_factory=set)
    rows = List()

    @invariant.post
    def refuses_x(self):
        if "x" in self.marks:
            raise ValidationError({"marks": ["x is not allowed"]})


class Leaky(Aggregate):
    marks: set[str] = field(default_factory=set)
    seen: set[str] = field(default_factory=set)

    @invariant.post
    def refuses_x_after_a_change(self):
        # The change below runs this invariant again, and "x" in ``seen`` stops it.
        if "x" in self.marks and "x" not in self.seen:
            self.seen.add("x")
            raise ValidationError({"marks": ["x is not allowed"]})


CHECKS: list[int] = []


class Counted(Aggregate):
    marks: set[str] = field(default_factory=set)
    rows = List()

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


class Desk(Aggregate):
    drawers = HasMany("Drawer")
    lamp = HasOne("Lamp")


class Drawer(Entity):
    marks: set[str] = field(default_factory=set)


class Lamp(Entity):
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
        RowsSent,
        Tray,
        Validated,
        ModelValidated,
        Owner,
        Badge,
        Meddled,
        Measured,
        Tally,
        Kept,
        Capped,
        Frozen,
        Guarded,
        Leaky,
        Counted,
        Shelf,
        Desk,
        Board,
        BoardOpened,
        CardPinned,
    ):
        test_domain.register(element)
    test_domain.register(Book, part_of=Shelf)
    test_domain.register(Drawer, part_of=Desk)
    test_domain.register(Lamp, part_of=Desk)
    test_domain.init(traverse=False)


class _Tag:
    def __init__(self, name: str) -> None:
        self.name = name


class _Unprintable:
    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Unprintable)

    def __hash__(self) -> int:
        return 1

    def __repr__(self) -> str:
        raise RuntimeError("no printed form")


class _Word(str):
    pass


class _Labels(set):
    pass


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

    def test_pop_takes_the_first_item_in_iteration_order(self):
        rng = random.Random(2754)
        for _ in range(50):
            tally = _loaded(Tally, numbers=set(rng.sample(range(-500, 500), 20)))
            first = next(iter(tally.numbers))

            assert tally.numbers.pop() == first
            assert first not in tally.numbers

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

    def test_augmented_assignment_on_a_nested_set_checks_once(self):
        counted = _loaded(Counted, rows=[{"a"}])
        CHECKS.clear()

        counted.rows[0] |= {"z"}

        assert counted.rows == [{"a", "z"}]
        assert len(CHECKS) == 1

    def test_augmented_assignment_through_another_object(self):
        counted = _loaded(Counted, marks={"a"})

        def change_through_a_tag():
            tag = _Tag("holder")
            tag.marks = counted.marks
            tag.marks |= {"z"}
            return weakref.ref(tag)

        # The set keeps no reference to the function's local variables.
        assert change_through_a_tag()() is None
        assert counted.marks == {"a", "z"}
        CHECKS.clear()

        counted.marks = counted.marks

        assert len(CHECKS) == 1

    def test_a_save_stores_the_change(self, test_domain):
        people = test_domain.repository_for(Person)
        person = Person(marks={"a"})
        people.add(person)

        loaded = people.get(person.id)
        loaded.marks.add("b")
        people.add(loaded)

        assert people.get(person.id).marks == {"a", "b"}

    @pytest.mark.parametrize(
        "child_of",
        [
            pytest.param(lambda desk: desk.drawers[0], id="has_many"),
            pytest.param(lambda desk: desk.lamp, id="has_one"),
        ],
    )
    def test_a_save_stores_the_change_on_a_child(self, test_domain, child_of):
        desks = test_domain.repository_for(Desk)
        desk = Desk(drawers=[Drawer(marks={"a"})], lamp=Lamp(marks={"a"}))
        desks.add(desk)

        loaded = desks.get(desk.id)
        version = loaded._version
        child_of(loaded).marks.add("b")
        desks.add(loaded)

        saved = desks.get(desk.id)
        assert child_of(saved).marks == {"a", "b"}
        assert saved._version == version + 1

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

    @pytest.mark.parametrize("operand", [{"a", "z"}, frozenset({"a", "z"})])
    @pytest.mark.parametrize(
        ("method", "expected"),
        [
            ("__ior__", {"a", "b", "z"}),
            ("__iand__", {"a"}),
            ("__isub__", {"b"}),
            ("__ixor__", {"b", "z"}),
        ],
    )
    def test_an_operator_accepts_a_set_or_a_frozenset(self, method, expected, operand):
        person = _loaded(Person, marks={"a", "b"})

        assert getattr(person.marks, method)(operand) is person.marks

        assert person.marks == expected
        assert person.state_.is_changed is True

    def test_an_argument_that_changes_the_field_while_it_is_read(self):
        person = _loaded(Person, marks={"a"})

        def items():
            person.marks.add("b")
            yield "c"

        person.marks.update(items())

        assert person.marks == {"a", "b", "c"}

    def test_augmented_assignment_in_a_function_with_many_names(self):
        # Python stores a name index above 255 with an ``EXTENDED_ARG``. The
        # test builds the function, because writing 300 names out is unreadable.
        names = "\n".join(f"        counted.name_{i}" for i in range(300))
        source = (
            f"def change(counted, read_names=False):\n"
            f"    if read_names:\n{names}\n"
            f"    counted.marks |= {{'z'}}\n"
        )
        namespace: dict[str, Any] = {}
        exec(source, namespace)
        counted = _loaded(Counted, marks={"a"})
        CHECKS.clear()

        namespace["change"](counted)

        assert counted.marks == {"a", "z"}
        assert len(CHECKS) == 1


class TestLoopOverTheSet:
    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(lambda s, item: s.discard(-1), id="discard-absent"),
            pytest.param(lambda s, item: s.add(item), id="add-held"),
            pytest.param(lambda s, item: s.update(set(s)), id="update-equal"),
        ],
    )
    def test_a_change_that_leaves_the_set_equal_skips_no_item(self, change):
        source = random.Random(2754)

        for _ in range(300):
            items = {source.randrange(200) for _ in range(9)}
            tally = _loaded(Tally, numbers=items)
            seen = []
            for item in tally.numbers:
                seen.append(item)
                change(tally.numbers, item)

            assert sorted(seen) == sorted(items)

    def test_a_change_of_size_in_the_loop_raises(self):
        person = _loaded(Person, marks={"a", "b", "c"})

        with pytest.raises(RuntimeError, match="changed size during iteration"):
            for mark in person.marks:
                person.marks.add(mark + "z")


class TestNestedSets:
    def test_a_set_in_a_list_assigned_from_an_event_is_a_copy(self):
        event = RowsSent(rows=[{"a"}])
        person = _loaded(Person)
        person.rows = event.rows
        person.state_.mark_saved()

        person.rows[0].add("b")

        assert person.rows == [{"a", "b"}]
        assert person.state_.is_changed is True
        assert event.rows == [{"a"}]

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

    def test_an_item_whose_repr_raises(self):
        held, equal = _Unprintable(), _Unprintable()
        person = _loaded(Person, rows=[{held}])
        nested = person.rows[0]

        # The intersection takes the item of its argument, so the set replaces
        # ``held`` with ``equal``.
        nested.intersection_update({equal})

        assert len(nested) == 1
        assert next(iter(nested)) is equal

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

    def test_min_length_refuses_a_removal(self):
        kept = _loaded(Kept, marks={"a"})

        with pytest.raises(ValidationError) as exc:
            kept.marks.remove("a")

        assert list(exc.value.messages) == ["marks"]
        assert kept.marks == {"a"}
        assert kept.state_.is_changed is False

    def test_a_validator_refuses_the_change(self):
        validated = _loaded(Validated, marks={"a"})

        with pytest.raises(ValidationError) as exc:
            validated.marks.add("x")

        assert exc.value.messages == {"marks": ["x is not allowed"]}
        assert validated.marks == {"a"}
        assert validated.state_.is_changed is False

    def test_the_choices_of_an_enum_refuse_the_change(self):
        validated = _loaded(Validated, colours={Colour.RED})

        with pytest.raises(ValidationError) as exc:
            validated.colours.add("green")

        assert list(exc.value.messages) == ["colours"]
        assert validated.colours == {Colour.RED}
        assert validated.state_.is_changed is False

        validated.colours.add("blue")

        assert validated.colours == {Colour.RED, Colour.BLUE}

    def test_a_model_validator_refuses_the_change(self):
        validated = _loaded(ModelValidated, marks={"a"})
        marks = validated.marks

        with pytest.raises(ValidationError):
            validated.marks.add("x")
        with pytest.raises(ValidationError):
            validated.marks = {"x"}

        assert validated.marks is marks
        assert validated.marks == {"a"}
        assert validated.state_.is_changed is False

        marks.add("b")

        assert validated.marks == {"a", "b"}
        assert validated.state_.is_changed is True

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(lambda m, mark: m.marks.add(mark), id="add"),
            pytest.param(lambda m, mark: setattr(m, "marks", {mark}), id="assign"),
        ],
    )
    @pytest.mark.parametrize(
        ("mark", "error"), [("x", ValidationError), ("broken", RuntimeError)]
    )
    def test_a_model_validator_that_assigns_other_fields_leaves_them(
        self, change, mark, error
    ):
        owner = Owner(name="Ann")
        meddled = _loaded(Meddled, marks={"a"}, owner=owner)

        with pytest.raises(error):
            change(meddled, mark)

        assert meddled.marks == {"a"}
        assert meddled.note == "old"
        assert meddled.badge is None
        assert meddled.owner_id == owner.id
        assert meddled.owner is owner
        assert meddled.state_.is_changed is False

    def test_a_refused_first_assignment_leaves_the_field_unset(self):
        validated = _loaded(ModelValidated)
        before = set(validated.model_fields_set)
        assert "marks" not in before

        with pytest.raises(ValidationError):
            validated.marks = {"x"}

        assert validated.model_fields_set == before

    def test_a_model_validator_refuses_the_change_in_an_atomic_block(self):
        validated = _loaded(ModelValidated, marks={"a"})

        with atomic_change(validated):
            with pytest.raises(ValidationError):
                validated.marks.add("x")
            validated.marks.add("b")

        assert validated.marks == {"a", "b"}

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

    def test_an_in_place_change_an_invariant_made_to_another_field_stays(self):
        leaky = _loaded(Leaky, marks={"a"})

        with pytest.raises(ValidationError):
            leaky.marks.add("x")

        assert leaky.marks == {"a"}
        assert leaky.seen == {"x"}
        assert leaky.state_.is_changed is False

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
        "apply_operator",
        [
            pytest.param(operator.ior, id="or"),
            pytest.param(operator.iand, id="and"),
            pytest.param(operator.isub, id="sub"),
            pytest.param(operator.ixor, id="xor"),
        ],
    )
    def test_an_operator_refuses_an_operand_that_is_not_a_set(self, apply_operator):
        person = _loaded(Person, marks={"a"})

        with pytest.raises(TypeError):
            apply_operator(person.marks, ["b"])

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

    def test_failed_block_restores_an_item_that_equals_its_replacement(self):
        measured = _loaded(Measured, readings={0.0})

        with pytest.raises(ValidationError):
            with atomic_change(measured):
                measured.readings.discard(0.0)
                measured.readings.add(-0.0)
                measured.readings.add(9.0)

        assert repr(measured.readings) == "{0.0}"

    def test_failed_block_restores_an_item_of_the_original_type(self):
        guarded = _loaded(Guarded, rows=[{"a"}])

        with pytest.raises(ValidationError):
            with atomic_change(guarded):
                guarded.rows[0].remove("a")
                guarded.rows[0].add(_Word("a"))
                guarded.marks.add("x")

        assert [type(item) for item in guarded.rows[0]] == [str]

    def test_failed_block_keeps_the_type_of_a_set_subclass(self):
        labels = _Labels({"a"})
        guarded = _loaded(Guarded, rows=[labels])

        with pytest.raises(ValidationError):
            with atomic_change(guarded):
                guarded.rows.append("b")
                guarded.marks.add("x")

        assert guarded.rows == [labels]
        assert guarded.rows[0] is labels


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

    def test_a_change_to_a_copied_child_leaves_the_source(self):
        drawer = _loaded(Drawer, marks={"a"})
        copied = copy.copy(drawer)

        copied.marks.add("b")

        assert copied.marks == {"a", "b"}
        assert copied.state_.is_changed is True
        assert drawer.marks == {"a"}
        assert drawer.state_.is_changed is False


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

    def test_a_deep_copy_copies_the_items(self):
        person = _loaded(Person, rows=[{_Tag("a")}])
        (tag,) = person.rows[0]

        (copied,) = copy.deepcopy(person.rows[0])

        assert copied is not tag
        assert copied.name == "a"

    def test_the_container_types_stay_out_of_the_public_api(self):
        assert "List" in protean.fields.__all__
        for name in protean.fields.__all__:
            assert "tracked" not in name.lower()
            assert (
                getattr(getattr(protean.fields, name), "__module__", "")
                != "protean.fields.tracked"
            )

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
