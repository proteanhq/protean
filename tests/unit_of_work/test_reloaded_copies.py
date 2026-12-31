"""An aggregate read more than once in one UnitOfWork is one instance."""

import copy

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import field


class Bumped(Event, part_of="Tally"):
    tally_id: str | None = None
    value: int | None = None


class Tally(Aggregate):
    name: str | None = field(max_length=50, default=None)
    value: int = 0

    def bump(self) -> None:
        self.value += 1
        self.raise_(Bumped(tally_id=self.id, value=self.value))


class Pinged(Event, part_of="Marker"):
    marker_id: str | None = None


class Marker(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def ping(self) -> None:
        self.raise_(Pinged(marker_id=self.id))


class Opened(Event, part_of="Ledger"):
    ledger_id: str | None = None


class Renamed(Event, part_of="Ledger"):
    ledger_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Ledger(Aggregate, event_sourced=True, fact_events=True):
    name: str | None = field(max_length=50, default=None)

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.ledger_id

    @apply
    def renamed(self, event: Renamed) -> None:
        self.name = event.name

    def rename(self, name: str) -> None:
        self.raise_(Renamed(ledger_id=self.id, name=name))


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Tally)
    test_domain.register(Bumped)
    test_domain.register(Marker)
    test_domain.register(Pinged)
    test_domain.register(Ledger)
    test_domain.register(Opened)
    test_domain.register(Renamed)
    test_domain.init(traverse=False)


@pytest.fixture
def tally(test_domain) -> Tally:
    tally = Tally(name="t")
    test_domain.repository_for(Tally).add(tally)
    return tally


def _bumped(test_domain, tally: Tally) -> list[tuple[int, int]]:
    messages = test_domain.event_store.read(f"{Tally.meta_.stream_category}-{tally.id}")
    return [
        (message.metadata.event_store.position, message.data["value"])
        for message in messages
        if message.metadata.headers.type == Bumped.__type__
    ]


def test_a_second_get_returns_the_instance_already_tracked(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with UnitOfWork():
        first = repo.get(tally.id)
        second = repo.get(tally.id)
        found = repo._dao.query.filter(name="t").all().first

        assert second is first
        assert found is first


def test_events_from_a_save_and_a_later_read_both_commit(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with UnitOfWork():
        first = repo.get(tally.id)
        first.bump()
        repo.add(first)

        second = repo.get(tally.id)
        second.bump()
        repo.add(second)

    assert _bumped(test_domain, tally) == [(0, 1), (1, 2)]


def test_events_raised_before_a_reread_are_kept(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with UnitOfWork():
        first = repo.get(tally.id)
        first.bump()

        second = repo.get(tally.id)
        second.bump()
        repo.add(second)

    assert _bumped(test_domain, tally) == [(0, 1), (1, 2)]


def test_a_write_by_another_transaction_still_conflicts(test_domain, tally):
    repo = test_domain.repository_for(Tally)
    concurrent = repo.get(tally.id)
    concurrent.bump()

    with pytest.raises(ExpectedVersionError), UnitOfWork():
        first = repo.get(tally.id)
        first.bump()
        repo.add(first)

        test_domain.event_store.append(concurrent._events[0])

        second = repo.get(tally.id)
        second.bump()
        repo.add(second)


def test_a_rollback_after_two_saves_restores_the_stored_version(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
        first = repo.get(tally.id)
        first.value += 1
        repo.add(first)

        second = repo.get(tally.id)
        second.value += 1
        repo.add(second)
        raise RuntimeError("abort")

    assert second._version == 0
    assert second._next_version == 1

    second.value += 1
    repo.add(second)
    assert repo.get(tally.id)._version == 1


def test_a_rollback_restores_the_version_of_each_saved_copy(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
        first = repo.get(tally.id)
        first.value = 1
        repo.add(first)

        second = copy.deepcopy(first)
        second.value = 2
        repo.add(second)
        raise RuntimeError("abort")

    assert second is not first
    assert (first._version, first._next_version) == (0, 1)
    assert (second._version, second._next_version) == (0, 1)

    first.value = 3
    repo.add(first)
    stored = repo.get(tally.id)
    assert (stored.value, stored._version) == (3, 1)


def test_aggregates_of_two_types_with_one_id_are_tracked_apart(test_domain):
    test_domain.repository_for(Tally).add(Tally(id="shared", name="t"))
    test_domain.repository_for(Marker).add(Marker(id="shared", name="m"))

    with UnitOfWork():
        tally = test_domain.repository_for(Tally).get("shared")
        marker = test_domain.repository_for(Marker).get("shared")
        tally.bump()
        marker.ping()
        test_domain.repository_for(Tally).add(tally)
        test_domain.repository_for(Marker).add(marker)

    store = test_domain.event_store
    assert len(store.read(f"{Tally.meta_.stream_category}-shared")) == 1
    assert len(store.read(f"{Marker.meta_.stream_category}-shared")) == 1


@pytest.fixture
def ledger(test_domain) -> Ledger:
    ledger = Ledger(name="l")
    ledger.raise_(Opened(ledger_id=ledger.id))
    test_domain.repository_for(Ledger).add(ledger)
    return ledger


def _ledger_streams(test_domain, ledger: Ledger) -> tuple[int, int]:
    store = test_domain.event_store
    category = Ledger.meta_.stream_category
    return (
        len(store.read(f"{category}-{ledger.id}")),
        len(store.read(f"{category}-fact-{ledger.id}")),
    )


def test_an_event_sourced_get_returns_the_instance_already_tracked(test_domain, ledger):
    repo = test_domain.repository_for(Ledger)

    with UnitOfWork():
        first = repo.get(ledger.id)
        second = repo.get(ledger.id)

        assert second is first


def test_events_raised_on_an_event_sourced_read_need_an_add_to_commit(
    test_domain, ledger
):
    with UnitOfWork():
        test_domain.repository_for(Ledger).get(ledger.id).rename("unsaved")

    assert _ledger_streams(test_domain, ledger) == (1, 1)


def test_an_add_after_an_event_sourced_read_commits_its_fact_event(test_domain, ledger):
    repo = test_domain.repository_for(Ledger)

    with UnitOfWork():
        loaded = repo.get(ledger.id)
        loaded.rename("saved")
        repo.add(loaded)

    assert _ledger_streams(test_domain, ledger) == (2, 2)


def test_a_lazy_query_returns_the_instance_already_tracked(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with UnitOfWork():
        first = repo.get(tally.id)
        query = repo._dao.query.filter(name="t")

        assert query.first is first
        assert query[0] is first
        assert list(query) == [first]
        assert next(iter(query)) is first


def test_a_lazy_query_outside_a_unit_of_work_returns_copies(test_domain, tally):
    query = test_domain.repository_for(Tally)._dao.query.filter(name="t")

    assert query.first is not query.first


def test_a_save_after_a_lazy_query_settles_the_original_instance(test_domain, tally):
    repo = test_domain.repository_for(Tally)

    with UnitOfWork():
        first = repo.get(tally.id)
        first.bump()
        repo.add(first)

        found = repo._dao.query.filter(name="t").first
        found.bump()
        repo.add(found)

    assert _bumped(test_domain, tally) == [(0, 1), (1, 2)]

    first.bump()
    repo.add(first)
    assert repo.get(tally.id).value == 3


def test_a_query_evaluated_before_the_unit_of_work_returns_the_tracked_instance(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query.filter(name="t")
    assert query.first is not None

    with UnitOfWork():
        tracked = repo.get(tally.id)
        tracked.bump()

        found = query.first
        assert found is tracked
        found.bump()
        repo.add(found)

    assert _bumped(test_domain, tally) == [(0, 1), (1, 2)]


def test_a_result_cached_before_the_unit_of_work_is_tracked_by_it(test_domain, tally):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query.filter(name="t")
    assert query.first is not None

    with UnitOfWork():
        found = query.first
        assert repo.get(tally.id) is found
        found.bump()
        repo.add(found)

    assert _bumped(test_domain, tally) == [(0, 1)]


def test_every_read_of_a_query_evaluated_earlier_returns_tracked_instances(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    other = Tally(name="t")
    repo.add(other)
    query = repo._dao.query.filter(name="t").order_by("id")
    assert len(query.items) == 2

    with UnitOfWork():
        tracked = repo.get(tally.id)
        first, second = query.items
        assert {first.id, second.id} == {tally.id, other.id}
        mine = first if first.id == tally.id else second
        assert mine is tracked

        reads = [list(query), [query[0], query[1]], [query.first, query.last]]
        assert all(read == [first, second] for read in reads)
        assert all(
            a is b for read in reads for a, b in zip(read, (first, second), strict=True)
        )

        first.bump()
        second.bump()
        repo.add(first)
        repo.add(second)

    assert _bumped(test_domain, tally) == [(0, 1)]
    assert _bumped(test_domain, other) == [(0, 1)]


def test_a_query_evaluated_before_the_unit_of_work_reads_the_stored_state_again(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query.filter(name="t")
    assert query.first.value == 0

    changed = repo.get(tally.id)
    changed.value = 5
    repo.add(changed)

    with UnitOfWork():
        assert query.first.value == 5


def test_a_raw_query_evaluated_before_the_unit_of_work_runs_again_in_it(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query
    query.raw('{"name": "t"}')

    changed = repo.get(tally.id)
    changed.value = 5
    repo.add(changed)

    with UnitOfWork():
        found = query.first
        assert found.value == 5
        assert repo.get(tally.id) is found


def test_a_query_read_again_after_its_unit_of_work_reads_the_stored_state(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query.filter(name="t")

    with UnitOfWork():
        assert query.first.value == 0

    changed = repo.get(tally.id)
    changed.value = 5
    repo.add(changed)

    assert query.first.value == 5


def test_a_unit_of_work_started_again_does_not_reuse_the_earlier_cache(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query.filter(name="t")
    uow = UnitOfWork()

    with uow:
        assert query.first.value == 0

    changed = repo.get(tally.id)
    changed.value = 5
    repo.add(changed)

    with uow:
        found = query.first
        assert found.value == 5
        assert repo.get(tally.id) is found


def test_a_projection_evaluated_before_the_unit_of_work_reads_the_stored_state(
    test_domain, tally
):
    repo = test_domain.repository_for(Tally)
    query = repo._dao.query.filter(name="t").only("id", "value")
    assert query.first.value == 0

    changed = repo.get(tally.id)
    changed.value = 5
    repo.add(changed)

    with UnitOfWork():
        assert query.first.value == 5


def test_a_raw_query_with_no_matches_runs_as_the_raw_query_again(test_domain, tally):
    repo = test_domain.repository_for(Tally)
    repo.add(Tally(name="other"))
    query = repo._dao.query
    assert query.raw('{"name": "missing"}').items == []

    with UnitOfWork():
        assert query.items == []

    assert query.items == []


def test_a_raw_query_that_failed_to_run_again_retries_as_the_raw_query(
    test_domain, tally, monkeypatch
):
    repo = test_domain.repository_for(Tally)
    repo.add(Tally(name="other"))
    query = repo._dao.query
    query.raw('{"name": "t"}')

    dao = repo._dao
    original_raw = dao.raw
    calls = []

    def failing_once(query_string, data=None):
        calls.append(query_string)
        if len(calls) == 1:
            raise RuntimeError("database unavailable")
        return original_raw(query_string, data)

    monkeypatch.setattr(dao, "raw", failing_once)

    with UnitOfWork():
        with pytest.raises(RuntimeError):
            query.first

        assert [item.id for item in query.items] == [tally.id]

    assert calls == ['{"name": "t"}', '{"name": "t"}']
