"""An entity with time fields cannot be built until ``domain.init()`` resolves its ``part_of``."""

import datetime
from types import SimpleNamespace

import pytest

from protean import Aggregate, Entity
from protean.core.value_object import value_object_from_entity
from protean.exceptions import IncorrectUsageError
from protean.fields import String, timestamp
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

    class Journal(Aggregate):
        name: String()

    class Entry(Entity):
        text: String()
        created_at: datetime.datetime = timestamp(on="create")

    class Revision(Entity):
        text: String()
        saved_at: datetime.datetime = timestamp(on="save")

    class Tag(Entity):
        text: String()

    class Line(Entity):
        text: String()
        added_at: datetime.datetime = timestamp(on="create")

    part_of = "Journal" if by_name else Journal
    domain.register(Journal, event_sourced=event_sourced)
    domain.register(Entry, part_of=part_of)
    domain.register(Revision, part_of=part_of)
    domain.register(Tag, part_of=part_of)
    domain.register(Line, part_of=Entry)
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
        vo = value_object_from_entity(entry_cls)(text="a", created_at=CHOSEN)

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


class TestAfterInit:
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
        vo = value_object_from_entity(entry_cls)(text="a", created_at=CHOSEN)

        entry = entry_cls.from_value_object(vo)

        assert entry.text == "a"
        assert NO_VALUE in refusal(lambda: entry.created_at)

    def test_a_state_stored_child_takes_the_clock_time(self, test_domain):
        entry_cls = declare(test_domain, event_sourced=False).Entry
        test_domain.init(traverse=False)
        test_domain.clock = FrozenClock(NOW)

        assert entry_cls(text="a").created_at == NOW
