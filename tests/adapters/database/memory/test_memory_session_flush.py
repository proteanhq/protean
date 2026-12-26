import contextlib
import threading
from unittest.mock import patch

import pytest

from protean import Aggregate, Entity, Event
from protean.adapters.database.memory import MemorySession
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import HasMany, Identifier, Integer, Reference, String
from tests.shared import provider_adapter


class Counter(Aggregate):
    value: Integer(default=0)


class User(Aggregate):
    name: String()

    def rename(self, name):
        self.name = name
        self.raise_(Renamed(id=self.id, name=name))


class Renamed(Event, part_of=User):
    id: Identifier()
    name: String()


class Gauge(Aggregate, database="secondary"):
    value: Integer(default=0)


class Shelf(Aggregate):
    name: String()
    boxes = HasMany("Box")


class Box(Entity, part_of=Shelf):
    label: String()
    shelf = Reference("Shelf")


class Rack(Aggregate, database="secondary"):
    name: String()
    bins = HasMany("Bin")


class Bin(Entity, part_of=Rack):
    label: String()
    rack = Reference("Rack")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Counter)
    test_domain.register(User)
    test_domain.register(Renamed)
    test_domain.init(traverse=False)


def _start_thread(test_domain, work):
    """Start ``work`` on its own thread and context, outside the open Unit of Work.

    Returns:
        The thread and the list that receives its result.
    """
    result = []

    def run():
        with test_domain.domain_context():
            result.append(work())

    thread = threading.Thread(target=run)
    thread.start()
    return thread, result


def _in_other_thread(test_domain, work):
    thread, result = _start_thread(test_domain, work)
    thread.join(timeout=10)
    assert result, "the thread did not finish"
    return result[0]


def _lock_is_held_elsewhere(session):
    """Return whether another thread finds ``session``'s provider lock taken."""
    acquired = []

    def probe():
        acquired.append(session._db["lock"].acquire(blocking=False))
        if acquired[0]:
            session._db["lock"].release()

    thread = threading.Thread(target=probe)
    thread.start()
    thread.join(timeout=10)
    return acquired == [False]


def _live_value(test_domain, identifier):
    return _in_other_thread(
        test_domain,
        lambda: test_domain.repository_for(Counter).get(identifier).value,
    )


def _set_value(test_domain, identifier, value):
    def work():
        counter = test_domain.repository_for(Counter).get(identifier)
        counter.value = value
        test_domain.repository_for(Counter).add(counter)
        return True

    return work


def _seed(test_domain):
    counter = Counter(value=0)
    test_domain.repository_for(Counter).add(counter)
    return counter.id


def test_flush_raises_when_another_writer_committed_first(test_domain):
    identifier = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    loser = repo.get(identifier)

    uow = UnitOfWork()
    uow.start()
    try:
        loser.value = 2
        repo.add(loser)
        _in_other_thread(test_domain, _set_value(test_domain, identifier, 1))
        with pytest.raises(ExpectedVersionError):
            uow._sessions["default"].flush()

        # The failed flush holds no lock: another thread still reads.
        assert _live_value(test_domain, identifier) == 1
    finally:
        uow.rollback()


def test_flush_of_a_current_write_passes_and_merges_nothing(test_domain):
    identifier = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(identifier)
    provider = provider_adapter(test_domain, "default")

    with UnitOfWork() as uow:
        counter.value = 3
        repo.add(counter)
        uow._sessions["default"].flush()
        schema = next(iter(provider._databases))
        assert provider._databases[schema][identifier]["value"] == 0

    assert _live_value(test_domain, identifier) == 3


def test_a_passed_flush_blocks_another_commit_until_this_commit(test_domain):
    identifier = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(identifier)

    with UnitOfWork() as uow:
        counter.value = 3
        repo.add(counter)
        uow._sessions["default"].flush()
        other, result = _start_thread(
            test_domain, _set_value(test_domain, identifier, 7)
        )
        other.join(timeout=0.5)
        assert other.is_alive()
        assert result == []

    other.join(timeout=10)
    assert result == [True]
    # The other writer ran after this commit, on the committed version.
    assert _live_value(test_domain, identifier) == 7


def test_rollback_after_a_passed_flush_releases_the_lock(test_domain):
    identifier = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(identifier)

    uow = UnitOfWork()
    uow.start()
    counter.value = 3
    repo.add(counter)
    uow._sessions["default"].flush()
    uow.rollback()

    assert _in_other_thread(test_domain, _set_value(test_domain, identifier, 5))
    assert _live_value(test_domain, identifier) == 5


def test_a_second_flush_keeps_one_hold(test_domain):
    identifier = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(identifier)

    with UnitOfWork() as uow:
        counter.value = 3
        repo.add(counter)
        uow._sessions["default"].flush()
        uow._sessions["default"].flush()

    # One commit released every hold the flushes took.
    assert _in_other_thread(test_domain, _set_value(test_domain, identifier, 4))


def test_a_failed_flush_after_a_passed_one_releases_the_lock(test_domain):
    current = _seed(test_domain)
    stale = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(current)
    loser = repo.get(stale)

    uow = UnitOfWork()
    uow.start()
    try:
        counter.value = 3
        repo.add(counter)
        # Commits after this session took its copy of the store.
        _in_other_thread(test_domain, _set_value(test_domain, stale, 1))
        uow._sessions["default"].flush()
        loser.value = 2
        repo.add(loser)
        with pytest.raises(ExpectedVersionError):
            uow._sessions["default"].flush()

        # The failed flush dropped the passed flush's hold too.
        assert _in_other_thread(test_domain, _set_value(test_domain, current, 8))
    finally:
        uow.rollback()


def test_close_after_a_passed_flush_releases_the_lock(test_domain):
    identifier = _seed(test_domain)
    session = provider_adapter(test_domain, "default").get_session()
    session.flush()
    session.close()

    assert _in_other_thread(test_domain, _set_value(test_domain, identifier, 6))


def test_no_commit_lands_between_the_flush_and_the_event_append(test_domain):
    """The lock holds back another thread's commit until the Unit of Work commits.

    No version conflict then arises after the Unit of Work stores its event.
    """
    user = User(id="u1", name="a")
    test_domain.repository_for(User).add(user)
    identifier = _seed(test_domain)

    store = test_domain.event_store
    append = store.append
    others = []

    def append_while_another_writer_runs(event):
        others.append(
            _start_thread(test_domain, _set_value(test_domain, identifier, 9))
        )
        others[0][0].join(timeout=0.5)
        return append(event)

    store.append = append_while_another_writer_runs
    try:
        with UnitOfWork():
            loaded = test_domain.repository_for(User).get("u1")
            loaded.rename("b")
            test_domain.repository_for(User).add(loaded)
            counter = test_domain.repository_for(Counter).get(identifier)
            counter.value = 1
            test_domain.repository_for(Counter).add(counter)
    finally:
        store.append = append

    assert others, "the append ran no other writer"
    other, result = others[0]
    other.join(timeout=10)
    assert result == [True]

    assert test_domain.repository_for(User).get("u1").name == "b"
    assert [
        m["data"]["name"]
        for m in store._adapter.get_all_messages()
        if "name" in m["data"]
    ] == ["b"]
    assert _live_value(test_domain, identifier) == 9


def test_opposite_enlistment_orders_across_two_providers_do_not_deadlock(
    test_domain,
):
    """Both commit, because each Unit of Work flushes the providers in the same order."""
    test_domain.config["databases"]["secondary"] = {"provider": "memory"}
    test_domain._initialize()
    test_domain.register(Gauge)
    test_domain.init(traverse=False)

    flush = MemorySession.flush
    flushed = threading.local()
    both_hold_one_lock = threading.Barrier(2)
    both_enlisted = threading.Barrier(2)

    def flush_then_wait_for_the_other_thread(session):
        flush(session)
        flushed.count = getattr(flushed, "count", 0) + 1
        if flushed.count == 1:
            # Without a fixed order each thread now holds one provider lock
            # and blocks on the other's. With it, the second thread is still
            # waiting for the first lock, so the barrier times out.
            with contextlib.suppress(threading.BrokenBarrierError):
                both_hold_one_lock.wait(timeout=0.5)

    committed = []

    def add_in_order(*aggregates):
        def run():
            with test_domain.domain_context(), UnitOfWork():
                for aggregate in aggregates:
                    test_domain.repository_for(type(aggregate)).add(aggregate)
                # A session snapshots its store under the provider lock, so
                # both threads enlist both providers before either flushes.
                both_enlisted.wait(timeout=10)
            committed.append(True)

        # A daemon thread, so a deadlock fails the test without hanging pytest.
        return threading.Thread(target=run, daemon=True)

    threads = [
        add_in_order(Counter(value=1), Gauge(value=1)),
        add_in_order(Gauge(value=2), Counter(value=2)),
    ]
    with patch.object(MemorySession, "flush", autospec=True) as patched:
        patched.side_effect = flush_then_wait_for_the_other_thread
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

    assert committed == [True, True]


@pytest.fixture
def two_providers(test_domain):
    test_domain.config["databases"]["secondary"] = {"provider": "memory"}
    test_domain._initialize()
    test_domain.register(Gauge)
    test_domain.register(Shelf)
    test_domain.register(Box)
    test_domain.register(Rack)
    test_domain.register(Bin)
    test_domain.init(traverse=False)
    return test_domain


def _run_in_opposite_orders(test_domain, first, second):
    """Run two Units of Work on two threads, one ``first`` then ``second``, one reversed.

    Each Unit of Work enlists both providers, then waits for the other thread.
    Between its two steps it waits for the other thread again, so each thread
    has taken its first step before either takes its second. A broken wait
    ends the thread before it commits.

    Returns:
        A ``True`` per Unit of Work that committed within 5 s.
    """
    both_enlisted = threading.Barrier(2)
    both_took_one_step = threading.Barrier(2)
    committed = []

    def in_order(*steps):
        def run():
            with test_domain.domain_context(), UnitOfWork():
                test_domain.repository_for(Counter).add(Counter())
                test_domain.repository_for(Gauge).add(Gauge())
                both_enlisted.wait(timeout=5)
                steps[0]()
                # Before the fix each thread holds one provider lock here,
                # and the second step blocks on the other thread's lock.
                both_took_one_step.wait(timeout=5)
                steps[1]()
            committed.append(True)

        # A daemon thread, so a deadlock fails the test without hanging pytest.
        return threading.Thread(target=run, daemon=True)

    threads = [in_order(first, second), in_order(second, first)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    return committed


def test_early_flushes_of_two_providers_in_opposite_orders_do_not_deadlock(
    two_providers,
):
    committed = _run_in_opposite_orders(
        two_providers,
        lambda: two_providers.repository_for(Counter)._dao.flush(),
        lambda: two_providers.repository_for(Gauge)._dao.flush(),
    )

    assert committed == [True, True]


def test_adds_with_has_many_children_to_two_providers_in_opposite_orders_commit(
    two_providers,
):
    def add_shelf():
        two_providers.repository_for(Shelf).add(
            Shelf(name="shelf", boxes=[Box(label="box")])
        )

    def add_rack():
        two_providers.repository_for(Rack).add(
            Rack(name="rack", bins=[Bin(label="bin")])
        )

    committed = _run_in_opposite_orders(two_providers, add_shelf, add_rack)

    assert committed == [True, True]
    shelves = two_providers.repository_for(Shelf)._dao.query.all().items
    racks = two_providers.repository_for(Rack)._dao.query.all().items
    assert sorted(len(shelf.boxes) for shelf in shelves) == [1, 1]
    assert sorted(len(rack.bins) for rack in racks) == [1, 1]


def test_an_early_flush_runs_flush_early_and_leaves_the_lock_free(
    test_domain, monkeypatch
):
    repo = test_domain.repository_for(Counter)
    adapter = provider_adapter(test_domain, "default")
    flush_early = adapter.flush_early
    flushed = []

    def record(session):
        flushed.append(session)
        flush_early(session)

    monkeypatch.setattr(adapter, "flush_early", record)

    with UnitOfWork() as uow:
        repo.add(Counter(value=1))
        repo._dao.flush()

        session = uow._sessions["default"]
        assert flushed == [session]
        assert not _lock_is_held_elsewhere(session)


def test_an_early_flush_waits_for_the_provider_lock(test_domain):
    adapter = provider_adapter(test_domain, "default")

    with UnitOfWork() as uow:
        test_domain.repository_for(Counter).add(Counter(value=1))
        session = uow._sessions["default"]

        def flush_early():
            adapter.flush_early(session)
            return True

        with session._db["lock"]:
            other, result = _start_thread(test_domain, flush_early)
            other.join(timeout=0.5)
            assert other.is_alive()
            assert result == []

        other.join(timeout=10)
        assert result == [True]


def test_an_early_flush_lets_another_thread_commit_before_this_commit(test_domain):
    identifier = _seed(test_domain)
    other = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(identifier)

    with UnitOfWork():
        counter.value = 3
        repo.add(counter)
        repo._dao.flush()

        assert _in_other_thread(test_domain, _set_value(test_domain, other, 4))

    assert _live_value(test_domain, identifier) == 3
    assert _live_value(test_domain, other) == 4


def test_an_early_flush_of_a_stale_version_raises_and_holds_no_lock(test_domain):
    identifier = _seed(test_domain)
    other = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    loser = repo.get(identifier)

    uow = UnitOfWork()
    uow.start()
    try:
        loser.value = 2
        repo.add(loser)
        _in_other_thread(test_domain, _set_value(test_domain, identifier, 1))
        with pytest.raises(ExpectedVersionError):
            repo._dao.flush()

        assert _in_other_thread(test_domain, _set_value(test_domain, other, 5))
    finally:
        uow.rollback()

    assert _live_value(test_domain, identifier) == 1


def test_a_commit_after_an_early_flush_refuses_a_newer_version_and_appends_no_event(
    test_domain,
):
    test_domain.repository_for(User).add(User(id="u1", name="a"))
    repo = test_domain.repository_for(User)

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            user = repo.get("u1")
            user.rename("b")
            repo.add(user)
            repo._dao.flush()

            def rename_to_c():
                newer = repo.get("u1")
                newer.name = "c"
                repo.add(newer)
                return True

            assert _in_other_thread(test_domain, rename_to_c)

    assert repo.get("u1").name == "c"
    assert [
        m["data"]["name"]
        for m in test_domain.event_store._adapter.get_all_messages()
        if "name" in m["data"]
    ] == []


def test_an_early_flush_keeps_the_hold_an_earlier_flush_took(test_domain):
    current = _seed(test_domain)
    stale = _seed(test_domain)
    other = _seed(test_domain)
    repo = test_domain.repository_for(Counter)
    counter = repo.get(current)
    loser = repo.get(stale)

    uow = UnitOfWork()
    uow.start()
    try:
        counter.value = 3
        repo.add(counter)
        # Commits after this session took its copy of the store.
        _in_other_thread(test_domain, _set_value(test_domain, stale, 1))
        # The Unit of Work's flush before commit takes the hold.
        uow._sessions["default"].flush()
        repo._dao.flush()
        assert _lock_is_held_elsewhere(uow._sessions["default"])

        loser.value = 2
        repo.add(loser)
        with pytest.raises(ExpectedVersionError):
            repo._dao.flush()
        assert _lock_is_held_elsewhere(uow._sessions["default"])
    finally:
        uow.rollback()

    assert _in_other_thread(test_domain, _set_value(test_domain, other, 4))
    assert _live_value(test_domain, other) == 4
