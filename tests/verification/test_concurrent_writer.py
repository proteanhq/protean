"""Concurrent writers never lose an update without an error, at several concurrency levels.

For each worker count, N writers load one aggregate at the same version and all
commit after a barrier. The count of successful writers equals the final
``_version`` of the aggregate. A silent lost update would report more successes
than versions. Exactly one writer wins the race for a version, and the
rest raise ``ExpectedVersionError``.

Hypothesis does not drive this threaded race, because a non-deterministic race
with side effects does not shrink to a useful reproduction. ``parametrize`` over
the concurrency level is the property here. The in-memory adapter's process lock
serializes the writers, so the test needs a real PostgreSQL backend. It runs only
in the full adapter suite.
"""

import threading

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError
from protean.fields import Integer, String
from tests.shared import POSTGRES_PORT, provider_adapter

pytestmark = pytest.mark.no_test_domain

_MAX_WORKERS = 8
_WORKER_COUNTS = [2, 3, 5, 8]

_built_domains: list[Domain] = []


def _new_domain(*args, **kwargs) -> Domain:
    """Return a new domain that ``_close_built_domains`` closes after the test."""
    domain = Domain(*args, **kwargs)
    _built_domains.append(domain)
    return domain


@pytest.fixture(autouse=True)
def _close_built_domains():
    """Close each domain a test left open, so the next test can register its classes."""
    yield
    while _built_domains:
        domain = _built_domains.pop()
        if not domain._closed:
            domain.close()


class OCCCounter(BaseAggregate):
    label: String(max_length=20, required=False)
    value: Integer(default=0)


@pytest.fixture
def concurrency_domain():
    """Yield a PostgreSQL domain with a connection pool sized for the widest race."""
    domain = _new_domain(
        name="Verification concurrency",
        config={
            "identity_type": "uuid",
            "databases": {
                "default": {
                    "provider": "postgresql",
                    "database_uri": (
                        f"postgresql://postgres:postgres@localhost:{POSTGRES_PORT}/postgres"
                    ),
                    "pool_size": _MAX_WORKERS + 4,
                    "max_overflow": 4,
                }
            },
        },
    )
    domain.register(OCCCounter)
    domain.init(traverse=False)

    provider = provider_adapter(domain, "default")
    # Materialize the model before ``create_all``.
    domain.repository_for(OCCCounter)._dao
    provider._metadata.create_all(provider._engine)
    try:
        with domain.domain_context():
            yield domain
    finally:
        provider._metadata.drop_all(provider._engine)
        provider.close()


@pytest.mark.postgresql
@pytest.mark.parametrize("workers", _WORKER_COUNTS)
def test_no_lost_update_at_any_concurrency(concurrency_domain, workers):
    domain = concurrency_domain

    with UnitOfWork():
        seed = OCCCounter(value=0)
        domain.repository_for(OCCCounter).add(seed)
    counter_id = seed.id

    # Every worker loads the same version before any commits, forcing a real race.
    load_barrier = threading.Barrier(workers, timeout=20)
    results: list[str] = []
    results_lock = threading.Lock()

    def worker(worker_no: int) -> None:
        try:
            with domain.domain_context(), UnitOfWork():
                repo = domain.repository_for(OCCCounter)
                counter = repo.get(counter_id)
                counter.value = worker_no + 1
                load_barrier.wait()
                repo.add(counter)
            outcome = "success"
        except ExpectedVersionError:
            outcome = "conflict"
        except Exception as exc:  # pragma: no cover — surfaced by the assertion below
            outcome = f"error:{type(exc).__name__}"
        with results_lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    success = results.count("success")
    conflict = results.count("conflict")

    assert len(results) == workers, results
    assert all(o in ("success", "conflict") for o in results), results

    with UnitOfWork():
        final = domain.repository_for(OCCCounter).get(counter_id)

    assert success == final._version, (
        f"lost update at {workers} workers: {success} successes, "
        f"version {final._version}"
    )
    assert success == 1
    assert conflict == workers - 1
