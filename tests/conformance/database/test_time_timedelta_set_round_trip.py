"""``time``, ``timedelta`` and ``set`` fields round-trip and filter on every database adapter."""

from datetime import time, timedelta

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Window(ValueObject):
    opens: time | None = None
    length: timedelta | None = None


class Slot(Aggregate):
    opens: time | None = None
    length: timedelta | None = None
    tags: set[str] = field(default_factory=set)
    counts: set[int] = field(default_factory=set)
    window = ValueObjectField(Window)


def make_slot(**kwargs):
    """Return a ``Slot`` with every set filled.

    Elasticsearch loads an empty list as a missing field, which the set field
    refuses, so every set holds an item.
    """
    kwargs.setdefault("tags", {"x"})
    kwargs.setdefault("counts", {0})
    return Slot(**kwargs)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Window)
    test_domain.register(Slot)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestRoundTrip:
    def test_an_aggregate_loads_each_value_equal(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        slot = make_slot(
            opens=time(9, 0, 0, 500),
            length=timedelta(days=-1, seconds=3600, microseconds=7),
            tags={"a", "b"},
            counts={1, 2},
        )
        repo.add(slot)

        loaded = repo.get(slot.id)

        assert loaded.opens == time(9, 0, 0, 500)
        assert loaded.length == timedelta(days=-1, seconds=3600, microseconds=7)
        assert type(loaded.length) is timedelta
        assert loaded.tags == {"a", "b"}
        assert type(loaded.tags) is set
        assert loaded.counts == {1, 2}
        assert type(loaded.counts) is set

    def test_an_embedded_value_object_loads_a_time_and_a_timedelta(
        self, test_domain, db
    ):
        repo = test_domain.repository_for(Slot)
        slot = make_slot(
            window=Window(opens=time(7, 30, 0, 25), length=timedelta(minutes=45))
        )
        repo.add(slot)

        loaded = repo.get(slot.id)

        assert loaded.window.opens == time(7, 30, 0, 25)
        assert loaded.window.length == timedelta(minutes=45)

    def test_a_selected_timedelta_loads_as_a_timedelta(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        repo.add(make_slot(length=timedelta(hours=3, microseconds=1)))

        record = repo._dao.query.only("length").all().first

        assert record.length == timedelta(hours=3, microseconds=1)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestFilters:
    @pytest.fixture
    def saved(self, test_domain, db):
        # Depending on ``db`` creates the tables before the aggregates are saved.
        repo = test_domain.repository_for(Slot)
        slots = {
            hours: make_slot(opens=time(hours), length=timedelta(hours=hours))
            for hours in (1, 2, 10)
        }
        for slot in slots.values():
            repo.add(slot)
        return slots

    def _ids(self, test_domain, *args, **kwargs):
        items = test_domain.repository_for(Slot)._dao.query.filter(*args, **kwargs)
        items = items.all().items
        assert len(items) > 0, "Expected matching aggregates but got none"
        return {item.id for item in items}

    def test_timedelta_greater_than(self, test_domain, saved):
        # The ten-hour slot fails a filter that compares text, where "10:00"
        # sorts before "1:30".
        assert self._ids(test_domain, length__gt=timedelta(hours=1, minutes=30)) == {
            saved[2].id,
            saved[10].id,
        }

    def test_time_less_than(self, test_domain, saved):
        assert self._ids(test_domain, opens__lt=time(1, 30)) == {saved[1].id}

    def test_timedelta_exact(self, test_domain, saved):
        assert self._ids(test_domain, length=timedelta(hours=2)) == {saved[2].id}

    def test_time_in_a_list(self, test_domain, saved):
        assert self._ids(test_domain, opens__in=[time(1), time(10)]) == {
            saved[1].id,
            saved[10].id,
        }

    def test_timedelta_in_a_q(self, test_domain, saved):
        assert self._ids(test_domain, Q(length__lte=timedelta(hours=1))) == {
            saved[1].id
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestBulkWrites:
    def test_update_all_writes_a_time_and_a_timedelta(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        early = make_slot(opens=time(6), length=timedelta(hours=1))
        late = make_slot(opens=time(20), length=timedelta(hours=1))
        repo.add(early)
        repo.add(late)

        updated = repo._dao.update_all(
            Q(opens__lt=time(12)),
            {"opens": time(6, 30, 0, 9), "length": timedelta(minutes=90)},
        )

        assert updated == 1
        loaded = repo.get(early.id)
        assert loaded.opens == time(6, 30, 0, 9)
        assert loaded.length == timedelta(minutes=90)
        assert repo.get(late.id).length == timedelta(hours=1)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestMicrosecondFilters:
    def test_timedelta_exact_to_the_microsecond(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        near = make_slot(length=timedelta(hours=2, microseconds=5))
        repo.add(near)
        repo.add(make_slot(length=timedelta(hours=2, microseconds=6)))

        items = (
            repo._dao.query.filter(length=timedelta(hours=2, microseconds=5))
            .all()
            .items
        )

        assert [item.id for item in items] == [near.id]

    def test_time_exact_to_the_microsecond(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        near = make_slot(opens=time(9, 0, 0, 5))
        repo.add(near)
        repo.add(make_slot(opens=time(9, 0, 0, 6)))

        items = repo._dao.query.filter(opens=time(9, 0, 0, 5)).all().items

        assert [item.id for item in items] == [near.id]
