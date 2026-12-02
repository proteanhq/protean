"""Two transactions that load the same aggregate version cannot both write it.

A non-atomic read-compare-write of the version lets both transactions write, and
one update is lost with no ``ExpectedVersionError``. A SQLAlchemy
``version_id_col`` guards the update flush with ``WHERE _version = :loaded``, and
a stale write raises ``StaleDataError``, which surfaces as
``ExpectedVersionError``.

The in-memory adapter holds a process-wide lock, so no two of its writes run at
the same time. The tests therefore need a real PostgreSQL server. They also need
one live connection per worker thread. The shared fixture sets ``pool_size = 1``,
so the tests build their
own domain with a pool sized for the workers.
"""

import threading

import pytest
from sqlalchemy import text

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import HasMany, Integer, Reference, String
from tests.shared import POSTGRES_PORT, provider_adapter

pytestmark = pytest.mark.no_test_domain

_WORKERS = 8


class OCCCounter(BaseAggregate):
    label: String(max_length=20, required=False)
    value: Integer(default=0)


class OCCOrder(BaseAggregate):
    label: String(max_length=20, required=False)
    lines = HasMany("OCCLine")


class OCCLine(BaseEntity):
    sku: String(max_length=20, required=True)
    quantity: Integer(default=0)

    # Named to match the HasMany back-reference derived from ``OCCOrder``.
    occ_order = Reference(OCCOrder)


@pytest.fixture
def concurrency_domain():
    domain = Domain(
        name="OCC concurrency",
        config={
            "identity_type": "uuid",
            "databases": {
                "default": {
                    "provider": "postgresql",
                    "database_uri": (
                        f"postgresql://postgres:postgres@localhost:{POSTGRES_PORT}/postgres"
                    ),
                    "pool_size": _WORKERS + 4,
                    "max_overflow": 4,
                }
            },
        },
    )
    domain.register(OCCCounter)
    domain.register(OCCOrder)
    domain.register(OCCLine, part_of=OCCOrder)
    domain.init(traverse=False)

    provider = provider_adapter(domain, "default")
    # Reading each DAO registers its table in the provider metadata, which has to
    # happen before create_all().
    domain.repository_for(OCCCounter)._dao
    domain.repository_for(OCCOrder)._dao
    domain.repository_for(OCCLine)._dao
    provider._metadata.create_all(provider._engine)
    try:
        with domain.domain_context():
            yield domain
    finally:
        provider._metadata.drop_all(provider._engine)
        provider.close()


def _seed_occ_order(domain):
    with UnitOfWork():
        seed = OCCOrder(label="seed")
        seed.add_lines(OCCLine(sku="A", quantity=0))
        domain.repository_for(OCCOrder).add(seed)
    return seed.id


@pytest.mark.postgresql
def test_concurrent_updates_do_not_silently_lose_writes(concurrency_domain):
    domain = concurrency_domain

    with UnitOfWork():
        seed = OCCCounter(value=0)
        domain.repository_for(OCCCounter).add(seed)
    counter_id = seed.id

    # Every worker loads version 0 before any worker commits. The writes are
    # then concurrent.
    load_barrier = threading.Barrier(_WORKERS, timeout=20)
    results: list[str] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        outcome: str
        try:
            with domain.domain_context(), UnitOfWork():
                repo = domain.repository_for(OCCCounter)
                counter = repo.get(counter_id)
                counter.label = f"w{worker_no}"
                counter.value = worker_no + 1
                load_barrier.wait()
                repo.add(counter)
            outcome = "success"
        except ExpectedVersionError:
            outcome = "conflict"
        except Exception as exc:  # The assertions below report it.
            outcome = f"error:{type(exc).__name__}"
        with results_lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(_WORKERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    success = results.count("success")
    conflict = results.count("conflict")

    # A missing outcome means the join timed out on a thread. Any outcome other
    # than success or conflict means a deadlock or a crash.
    assert len(results) == _WORKERS, results
    assert all(o in ("success", "conflict") for o in results), results
    # The barrier forces a real race, so at least one writer loses it.
    assert conflict >= 1, results

    with UnitOfWork():
        final = domain.repository_for(OCCCounter).get(counter_id)

    # Each success advances the version exactly once, so the successes equal the
    # final stored version. When an update is lost with no error, the workers
    # report more successes than versions.
    assert success == final._version, (
        f"lost update: {success} successes but version is {final._version}"
    )
    assert success == 1
    assert conflict == _WORKERS - 1
    assert final.value in range(1, _WORKERS + 1)


@pytest.mark.postgresql
def test_flush_time_version_conflict_raises_expected_version_error(concurrency_domain):
    domain = concurrency_domain

    with UnitOfWork():
        seed = OCCCounter(value=0)
        domain.repository_for(OCCCounter).add(seed)
    counter_id = seed.id

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            repo = domain.repository_for(OCCCounter)
            counter = repo.get(counter_id)
            counter.value = 5
            repo.add(counter)

            # An independent connection advances the row's version after the read
            # and the add in the UoW, and before the deferred flush at commit.
            provider = provider_adapter(domain, "default")
            with provider._engine.connect() as conn:
                conn.execute(
                    text(
                        "UPDATE occ_counter SET _version = _version + 1 WHERE id = :id"
                    ),
                    {"id": counter_id},
                )
                conn.commit()
            # The UoW commits when the with block ends. The flush then raises
            # StaleDataError, which surfaces as ExpectedVersionError.


@pytest.mark.postgresql
def test_concurrent_child_only_updates_do_not_silently_lose_writes(concurrency_domain):
    """The root version guards a write that changes only a child field and raises no event.

    Without the propagation from child to root, Protean never saves the root again.
    Every writer then wins, and updates are lost with no error.
    """
    domain = concurrency_domain

    order_id = _seed_occ_order(domain)

    # Every worker loads version 0 before any of them commits. Each worker
    # writes its own child value. The test reads the winning writer from the
    # surviving value.
    load_barrier = threading.Barrier(_WORKERS, timeout=20)
    results: list[tuple[int, str]] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        outcome: str
        try:
            with domain.domain_context(), UnitOfWork():
                repo = domain.repository_for(OCCOrder)
                order = repo.get(order_id)
                order.lines[0].quantity = worker_no + 1
                load_barrier.wait()
                repo.add(order)
            outcome = "success"
        except ExpectedVersionError:
            outcome = "conflict"
        except Exception as exc:  # The assertions below report it.
            outcome = f"error:{type(exc).__name__}"
        with results_lock:
            results.append((worker_no, outcome))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(_WORKERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    winners = [w for w, o in results if o == "success"]
    conflict = sum(1 for _, o in results if o == "conflict")

    assert len(results) == _WORKERS, results
    assert all(o in ("success", "conflict") for _, o in results), results

    with UnitOfWork():
        final = domain.repository_for(OCCOrder).get(order_id)

    # A child-only change advances the root version, so exactly one writer wins
    # the race for version 0 and the rest conflict. When an update is lost with no
    # error, the workers would report more successes than the final version.
    assert len(winners) == final._version, (
        f"lost update: {len(winners)} successes but version is {final._version}"
    )
    assert len(winners) == 1
    assert conflict == _WORKERS - 1
    # The surviving child value belongs to the single winning writer. This check
    # also catches a version bumped without the write.
    assert final.lines[0].quantity == winners[0] + 1


@pytest.mark.postgresql
def test_child_only_flush_conflict_raises_expected_version_error(concurrency_domain):
    """A child-only change flushes the root UPDATE at ``repo.add``.

    The aggregate has child rows to order. The ``flush`` at ``repo.add`` therefore
    runs the root UPDATE before the UoW commits. Another
    connection bumps the version between the read and that flush, so the
    ``version_id_col`` predicate matches zero rows. That flush raises
    ``StaleDataError``, which surfaces as ``ExpectedVersionError``, as on the
    commit path.
    """
    domain = concurrency_domain

    order_id = _seed_occ_order(domain)

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            repo = domain.repository_for(OCCOrder)
            order = repo.get(order_id)
            order.lines[0].quantity = 5

            # An independent connection advances the root's version after the read
            # and the change in the UoW, and before the forced flush at add time.
            provider = provider_adapter(domain, "default")
            with provider._engine.connect() as conn:
                conn.execute(
                    text("UPDATE occ_order SET _version = _version + 1 WHERE id = :id"),
                    {"id": order_id},
                )
                conn.commit()

            repo.add(order)

    # The conflicting UoW rolled back. The out-of-band bump moved the version from
    # 0 to 1. The failed add made no second bump.
    with UnitOfWork():
        final = domain.repository_for(OCCOrder).get(order_id)
    assert final._version == 1
    assert final.lines[0].quantity == 0


@pytest.mark.postgresql
def test_concurrent_dao_updates_do_not_silently_lose_writes(concurrency_domain):
    domain = concurrency_domain

    with UnitOfWork():
        seed = OCCCounter(value=0)
        domain.repository_for(OCCCounter).add(seed)
    counter_id = seed.id

    load_barrier = threading.Barrier(_WORKERS, timeout=20)
    results: list[str] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        outcome: str
        try:
            with domain.domain_context(), UnitOfWork():
                repo = domain.repository_for(OCCCounter)
                counter = repo.get(counter_id)
                load_barrier.wait()
                repo._dao.update(counter, value=worker_no + 1)
            outcome = "success"
        except ExpectedVersionError:
            outcome = "conflict"
        except Exception as exc:  # The assertions below report it.
            outcome = f"error:{type(exc).__name__}"
        with results_lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(_WORKERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    success = results.count("success")
    conflict = results.count("conflict")

    assert len(results) == _WORKERS, results
    assert all(o in ("success", "conflict") for o in results), results
    assert conflict >= 1, results

    with UnitOfWork():
        final = domain.repository_for(OCCCounter).get(counter_id)

    # Each success advances the version once, so a silent lost update would
    # report more successes than the final version.
    assert success == final._version, (
        f"lost update via update(): {success} successes but version is {final._version}"
    )
    assert success == 1
    assert conflict == _WORKERS - 1
