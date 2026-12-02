"""``MemorySession.commit`` compares and sets each version under the provider lock.

The commit checks each version against the live store, then merges only its own
records, key by key. The PostgreSQL suite
(``sqlalchemy_repo/postgresql/test_postgresql_occ_concurrency.py``) tests the same
property on PostgreSQL.
"""

import threading

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import HasMany, Integer, Reference, String
from protean.utils import occ_trace
from tests.shared import provider_adapter

_WORKERS = 8


class Counter(BaseAggregate):
    label: String(max_length=20, required=False)
    value: Integer(default=0)


class Order(BaseAggregate):
    label: String(max_length=20, required=False)
    lines = HasMany("OrderLine")


class OrderLine(BaseEntity):
    sku: String(max_length=20, required=True)
    quantity: Integer(default=0)

    order = Reference(Order)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Counter)
    test_domain.register(Order)
    test_domain.register(OrderLine, part_of=Order)
    test_domain.init(traverse=False)


def _seed_counter(test_domain):
    with UnitOfWork():
        seed = Counter(value=0)
        test_domain.repository_for(Counter).add(seed)
    return seed.id


def _seed_order(test_domain):
    with UnitOfWork():
        seed = Order(label="seed")
        seed.add_lines(OrderLine(sku="A", quantity=0))
        test_domain.repository_for(Order).add(seed)
    return seed.id


def _run_workers(worker):
    threads = [
        threading.Thread(target=worker, args=(i,), daemon=True) for i in range(_WORKERS)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    # A thread still alive means it hung past the join timeout; fail loudly here
    # rather than letting a live thread mutate shared state under later asserts.
    assert not any(thread.is_alive() for thread in threads), (
        "a worker thread did not finish within the join timeout"
    )


def test_concurrent_updates_do_not_silently_lose_writes(test_domain):
    """Every worker loads version 0 before any commit, so the writes race.

    One writer wins and the rest raise ``ExpectedVersionError`` (#1258).
    """
    counter_id = _seed_counter(test_domain)

    load_barrier = threading.Barrier(_WORKERS, timeout=20)
    results: list[tuple[int, str]] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        try:
            with test_domain.domain_context(), UnitOfWork():
                repo = test_domain.repository_for(Counter)
                counter = repo.get(counter_id)
                counter.label = f"w{worker_no}"
                counter.value = worker_no + 1
                load_barrier.wait()
                repo.add(counter)
            outcome = "success"
        except ExpectedVersionError:
            outcome = "conflict"
        except Exception as exc:  # surfaced via the assertion below
            outcome = f"error:{type(exc).__name__}:{exc}"
        with results_lock:
            results.append((worker_no, outcome))

    _run_workers(worker)

    winners = [w for w, o in results if o == "success"]
    conflict = sum(1 for _, o in results if o == "conflict")

    assert len(results) == _WORKERS, results
    assert all(o in ("success", "conflict") for _, o in results), results

    with UnitOfWork():
        final = test_domain.repository_for(Counter).get(counter_id)

    # The invariant the bug violated: each success advances the version once, so
    # successes == final version. A silent lost update reports more successes.
    assert len(winners) == final._version, (
        f"lost update: {len(winners)} successes but version is {final._version}"
    )
    assert len(winners) == 1, results
    assert conflict == _WORKERS - 1, results
    # The surviving value belongs to the single winning writer — not just "some
    # writer's value", which a version bumped without the write would also pass.
    assert final.value == winners[0] + 1, (winners, final.value)


def test_concurrent_child_only_updates_do_not_silently_lose_writes(test_domain):
    """The aggregate root is the concurrency boundary, so its version guards a child."""
    order_id = _seed_order(test_domain)

    load_barrier = threading.Barrier(_WORKERS, timeout=20)
    results: list[tuple[int, str]] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        try:
            with test_domain.domain_context(), UnitOfWork():
                repo = test_domain.repository_for(Order)
                order = repo.get(order_id)
                order.lines[0].quantity = worker_no + 1
                load_barrier.wait()
                repo.add(order)
            outcome = "success"
        except ExpectedVersionError:
            outcome = "conflict"
        except Exception as exc:  # surfaced via the assertion below
            outcome = f"error:{type(exc).__name__}:{exc}"
        with results_lock:
            results.append((worker_no, outcome))

    _run_workers(worker)

    winners = [w for w, o in results if o == "success"]
    conflict = sum(1 for _, o in results if o == "conflict")

    assert len(results) == _WORKERS, results
    assert all(o in ("success", "conflict") for _, o in results), results

    with UnitOfWork():
        final = test_domain.repository_for(Order).get(order_id)

    assert len(winners) == final._version, (
        f"lost update: {len(winners)} successes but version is {final._version}"
    )
    assert len(winners) == 1, results
    assert conflict == _WORKERS - 1, results
    # The surviving child value belongs to the single winning writer.
    assert final.lines[0].quantity == winners[0] + 1


def test_concurrent_updates_to_distinct_aggregates_all_succeed(test_domain):
    ids = [_seed_counter(test_domain) for _ in range(_WORKERS)]

    load_barrier = threading.Barrier(_WORKERS, timeout=20)
    results: list[str] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        try:
            with test_domain.domain_context(), UnitOfWork():
                repo = test_domain.repository_for(Counter)
                counter = repo.get(ids[worker_no])
                counter.value = worker_no + 100
                load_barrier.wait()
                repo.add(counter)
            outcome = "success"
        except Exception as exc:  # surfaced via the assertion below
            outcome = f"error:{type(exc).__name__}:{exc}"
        with results_lock:
            results.append(outcome)

    _run_workers(worker)

    assert results == ["success"] * _WORKERS, results

    with UnitOfWork():
        repo = test_domain.repository_for(Counter)
        for worker_no, identifier in enumerate(ids):
            final = repo.get(identifier)
            assert final._version == 1, (worker_no, final._version)
            assert final.value == worker_no + 100, (worker_no, final.value)


def test_commit_time_version_conflict_raises_expected_version_error(test_domain):
    counter_id = _seed_counter(test_domain)
    provider = provider_adapter(test_domain, "default")

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            repo = test_domain.repository_for(Counter)
            counter = repo.get(counter_id)
            counter.value = 5
            repo.add(counter)

            # Advance the live row's version out-of-band (the memory analog of a
            # commit from an independent connection). The UoW's snapshot still
            # shows the old version, so only the commit-time check catches it.
            provider._databases["counter"][counter_id]["_version"] += 1

    with UnitOfWork():
        final = test_domain.repository_for(Counter).get(counter_id)
    assert final._version == 1
    assert final.value == 0


def test_commit_time_vanished_record_raises_expected_version_error(test_domain):
    counter_id = _seed_counter(test_domain)
    provider = provider_adapter(test_domain, "default")

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            repo = test_domain.repository_for(Counter)
            counter = repo.get(counter_id)
            counter.value = 5
            repo.add(counter)

            del provider._databases["counter"][counter_id]

    assert counter_id not in provider._databases["counter"]


def test_create_then_update_same_aggregate_in_one_uow_commits_cleanly(test_domain):
    """A record created in the session has no live version, and the check accepts ``None``."""
    with UnitOfWork():
        repo = test_domain.repository_for(Counter)
        counter = Counter(value=1)
        repo.add(counter)
        counter.value = 2
        repo.add(counter)
    counter_id = counter.id

    persisted = test_domain.repository_for(Counter).get(counter_id)
    assert persisted.value == 2


def test_commit_emits_the_occ_trace_the_spec_checks(test_domain):
    """The winner records a ``committed`` event and each loser a ``conflicted`` event.

    With the recorder active, ``MemorySession.commit`` records each compare-and-set
    against the same base. The spec check script (``specs/check.sh``) feeds this log
    to TLC. TLC confirms that the OCC spec (``specs/OCC.tla``) permits this log (#1382).
    """
    counter_id = _seed_counter(test_domain)

    load_barrier = threading.Barrier(_WORKERS, timeout=20)

    def worker(worker_no: int) -> None:
        try:
            with test_domain.domain_context(), UnitOfWork():
                repo = test_domain.repository_for(Counter)
                counter = repo.get(counter_id)
                counter.value = worker_no + 1
                load_barrier.wait()
                repo.add(counter)
        except ExpectedVersionError:
            pass  # a losing writer; the tracer already recorded the conflict

    with occ_trace.capture() as events:
        _run_workers(worker)
        recorded = list(events)

    committed = [e for e in recorded if e["outcome"] == "committed"]
    conflicted = [e for e in recorded if e["outcome"] == "conflicted"]

    assert len(recorded) == _WORKERS, recorded
    assert len(committed) == 1, recorded
    assert len(conflicted) == _WORKERS - 1, recorded

    assert {e["stream"] for e in recorded} == {f"counter:{counter_id}"}
    assert all(e["base"] == 0 for e in recorded), recorded

    assert committed[0]["version_after"] == 1, committed
    assert all(e["version_after"] == 1 for e in conflicted), conflicted


def test_uncontended_commits_record_one_clean_event_each(test_domain):
    """Each uncontended commit records one ``committed`` event and no ``conflicted`` event.

    The no-conflict trace file (``specs/traces/occ_no_conflict.jsonl``) holds a trace
    of the same shape (#1382).
    """
    # Seeded outside the capture: an inactive recorder must contribute nothing.
    counter_id = _seed_counter(test_domain)
    assert occ_trace.is_active() is False

    with occ_trace.capture() as events:
        for _ in range(2):
            with test_domain.domain_context(), UnitOfWork():
                repo = test_domain.repository_for(Counter)
                counter = repo.get(counter_id)
                counter.value = counter.value + 1
                repo.add(counter)
        recorded = list(events)

    assert [e["outcome"] for e in recorded] == ["committed", "committed"], recorded
    assert [e["base"] for e in recorded] == [0, 1], recorded
    assert [e["version_after"] for e in recorded] == [1, 2], recorded


def test_version_checked_then_deleted_record_is_not_traced(test_domain):
    """An update then a delete in one session leaves no row, so the commit records nothing.

    The OCC spec models only a compare-and-set that advances the version. A committed
    event for the delete would carry a ``version_after`` of None (#1382).
    """
    counter_id = _seed_counter(test_domain)

    with occ_trace.capture() as events:
        with test_domain.domain_context(), UnitOfWork():
            repo = test_domain.repository_for(Counter)
            counter = repo.get(counter_id)
            counter.value = 5
            repo.add(counter)
            repo._dao.delete(counter)
        recorded = list(events)

    assert recorded == [], recorded
