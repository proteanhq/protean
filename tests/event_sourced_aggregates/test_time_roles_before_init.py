"""The constructor refuses an entity with time fields while its ``part_of`` chain is incomplete."""

import datetime
from types import SimpleNamespace

import pytest

from protean import Aggregate, Entity
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import field, timestamp
from protean.ir.diagnostics import DiagnosticCode
from tests.shared import FrozenClock

CHOSEN = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=datetime.UTC)
NOW = datetime.datetime(2026, 5, 1, 12, 0, tzinfo=datetime.UTC)

UNRESOLVED = (
    "`Entry` belongs to `Journal`, which is not resolved to a class yet. "
    "Call `domain.init()` before building `Entry`."
)
NO_VALUE = "`Entry.created_at` holds no value yet"


def declare(domain, *, event_sourced=True, by_name=True) -> SimpleNamespace:
    """Register new classes, so no earlier ``init()`` has resolved their ``part_of``."""

    class Journal(Aggregate, event_sourced=event_sourced):
        name: str | None = None

    part_of = "Journal" if by_name else Journal

    class Entry(Entity, part_of=part_of):
        text: str | None = None
        created_at: datetime.datetime = timestamp(on="create")

    class Revision(Entity, part_of=part_of):
        text: str | None = None
        saved_at: datetime.datetime = timestamp(on="save")

    class Tag(Entity, part_of=part_of):
        text: str | None = None

    class Line(Entity, part_of=Entry):
        text: str | None = None
        added_at: datetime.datetime = timestamp(on="create")

    domain.register(Journal)
    domain.register(Entry)
    domain.register(Revision)
    domain.register(Tag)
    domain.register(Line)
    return SimpleNamespace(
        Journal=Journal, Entry=Entry, Revision=Revision, Tag=Tag, Line=Line
    )


def refusal(build) -> str:
    with pytest.raises(IncorrectUsageError) as exc:
        build()
    return str(exc.value)


class TestBeforeInit:
    def test_the_constructor_raises(self, test_domain):
        entry_cls = declare(test_domain).Entry

        assert refusal(lambda: entry_cls(text="a")) == UNRESOLVED

    def test_the_constructor_raises_for_an_explicit_time(self, test_domain):
        entry_cls = declare(test_domain).Entry

        assert refusal(lambda: entry_cls(text="b", created_at=CHOSEN)) == UNRESOLVED

    def test_from_value_object_raises(self, test_domain):
        entry_cls = declare(test_domain).Entry
        vo = _value_object_from_entity(entry_cls)(text="a", created_at=CHOSEN)

        assert refusal(lambda: entry_cls.from_value_object(vo)) == UNRESOLVED

    def test_an_on_save_field_alone_raises(self, test_domain):
        revision_cls = declare(test_domain).Revision

        assert refusal(lambda: revision_cls(text="a")) == (
            "`Revision` belongs to `Journal`, which is not resolved to a class yet. "
            "Call `domain.init()` before building `Revision`."
        )

    def test_a_grandchild_raises_for_the_string_on_its_parent(self, test_domain):
        line_cls = declare(test_domain).Line

        assert refusal(lambda: line_cls(text="a")) == (
            "`Line` belongs to `Journal`, which is not resolved to a class yet. "
            "Call `domain.init()` before building `Line`."
        )

    def test_a_child_of_a_state_stored_aggregate_raises(self, test_domain):
        entry_cls = declare(test_domain, event_sourced=False).Entry

        assert refusal(lambda: entry_cls(text="a")) == UNRESOLVED

    def test_an_entity_with_no_time_field_builds(self, test_domain):
        tag_cls = declare(test_domain).Tag

        assert tag_cls(text="a").text == "a"

    def test_a_part_of_class_builds_with_the_time_unset(self, test_domain):
        entry = declare(test_domain, by_name=False).Entry(text="a")

        assert entry.to_dict()["created_at"] is None
        assert NO_VALUE in refusal(lambda: entry.created_at)

    def test_a_great_grandchild_raises(self, test_domain):
        class Note(Entity, part_of=declare(test_domain).Line):
            noted_at: datetime.datetime = timestamp(on="create")

        test_domain.register(Note)

        assert refusal(Note) == (
            "`Note` belongs to `Journal`, which is not resolved to a class yet. "
            "Call `domain.init()` before building `Note`."
        )

    def test_an_inherited_time_field_raises(self, test_domain):
        class Timed(Entity):
            created_at: datetime.datetime = timestamp(on="create")

        class Entry(Timed, part_of="Journal"):
            text: str | None = None

        test_domain.register(Entry)

        assert refusal(lambda: Entry(text="a")) == UNRESOLVED

    def test_the_refusal_comes_before_the_init_false_refusal(self, test_domain):
        class Entry(Entity, part_of="Journal"):
            code: str = field(init=False, default="x")
            created_at: datetime.datetime = timestamp(on="create")

        test_domain.register(Entry)

        assert refusal(lambda: Entry(code="y")) == UNRESOLVED

    def test_from_value_object_raises_when_init_runs_during_the_call(self, test_domain):
        """``init()`` on another thread can finish while ``from_value_object()`` runs."""

        class Journal(Aggregate, event_sourced=True):
            name: str | None = None

        class Entry(Entity, part_of="Journal"):
            created_at: datetime.datetime = timestamp(on="create")

            def __init__(self, **values):
                test_domain.init(traverse=False)
                super().__init__(**values)

        test_domain.register(Journal)
        test_domain.register(Entry)
        vo = _value_object_from_entity(Entry)(created_at=CHOSEN)

        assert refusal(lambda: Entry.from_value_object(vo)) == UNRESOLVED


class TestUnregisteredClasses:
    """The registration and abstract errors name the fix, so they win over the ``init()`` advice."""

    def test_an_unregistered_entity_raises_the_registration_error(self, test_domain):
        class Entry(Entity, part_of="Journal"):
            created_at: datetime.datetime = timestamp(on="create")

        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            Entry()

        assert "`Entry` is not registered in a domain" in str(exc.value)
        assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_an_abstract_entity_raises_the_abstract_error(self):
        class Entry(Entity, part_of="Journal", abstract=True):
            created_at: datetime.datetime = timestamp(on="create")

        with pytest.raises(NotSupportedError, match="Entry class has been marked"):
            Entry()

    def test_an_entity_registered_after_init_names_the_domain(self, test_domain):
        test_domain.init(traverse=False)
        entry_cls = declare(test_domain).Entry

        with pytest.raises(IncorrectUsageError) as exc:
            entry_cls(text="a")

        assert (
            f"`Entry` was registered in domain `{test_domain.name}` after its `init()`"
            in str(exc.value)
        )
        assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_an_unregistered_aggregate_class_raises_until_registered(self, test_domain):
        class Journal(Aggregate, event_sourced=True):
            name: str | None = None

        class Entry(Entity, part_of=Journal):
            text: str | None = None
            created_at: datetime.datetime = timestamp(on="create")

        test_domain.register(Entry)
        assert "`Journal` is not registered in a domain" in refusal(
            lambda: Entry(text="a")
        )

        test_domain.register(Journal)
        entry = Entry(text="a")

        assert entry.text == "a"
        assert NO_VALUE in refusal(lambda: entry.created_at)

    def test_an_unregistered_parent_entity_raises_until_registered(self, test_domain):
        class Journal(Aggregate, event_sourced=True):
            name: str | None = None

        class Entry(Entity, part_of=Journal):
            text: str | None = None

        class Line(Entity, part_of=Entry):
            text: str | None = None
            added_at: datetime.datetime = timestamp(on="create")

        test_domain.register(Journal)
        test_domain.register(Line)
        assert "`Entry` is not registered in a domain" in refusal(
            lambda: Line(text="a")
        )

        test_domain.register(Entry)
        line = Line(text="a")

        assert line.text == "a"
        assert "`Line.added_at` holds no value yet" in refusal(lambda: line.added_at)


class TestAfterInit:
    def test_a_part_of_cycle_does_not_hang_the_constructor(self, test_domain):
        class Entry(Entity, part_of="Line"):
            created_at: datetime.datetime = timestamp(on="create")

        class Line(Entity, part_of="Entry"):
            text: str | None = None

        test_domain.register(Entry)
        test_domain.register(Line)
        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)
        test_domain.clock = FrozenClock(NOW)

        assert Entry().created_at == NOW

    def test_an_event_sourced_child_builds_with_the_time_unset(self, test_domain):
        entry_cls = declare(test_domain).Entry
        test_domain.init(traverse=False)

        entry = entry_cls(text="c")

        assert entry.text == "c"
        assert NO_VALUE in refusal(lambda: entry.created_at)

    def test_an_explicit_time_raises_type_error(self, test_domain):
        entry_cls = declare(test_domain).Entry
        test_domain.init(traverse=False)

        with pytest.raises(TypeError, match="created_at"):
            entry_cls(text="d", created_at=CHOSEN)

    def test_from_value_object_leaves_the_time_unset(self, test_domain):
        entry_cls = declare(test_domain).Entry
        test_domain.init(traverse=False)
        vo = _value_object_from_entity(entry_cls)(text="a", created_at=CHOSEN)

        entry = entry_cls.from_value_object(vo)

        assert entry.text == "a"
        assert NO_VALUE in refusal(lambda: entry.created_at)

    def test_a_state_stored_child_takes_the_clock_time(self, test_domain):
        entry_cls = declare(test_domain, event_sourced=False).Entry
        test_domain.init(traverse=False)
        test_domain.clock = FrozenClock(NOW)

        assert entry_cls(text="a").created_at == NOW
