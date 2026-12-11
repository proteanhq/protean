"""``DAO.claim`` finds and claims rows in one atomic step for the outbox processor.

These tests run on the in-memory adapter. The SQLAlchemy ``FOR UPDATE SKIP
LOCKED`` path has its own tests under ``tests/adapters/database/``.
"""

import threading

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import DateTime, Integer, String
from protean.infra import dao as dao_module
from protean.infra.dao import _read_claim_candidates
from protean.utils.query import Q


class Job(BaseAggregate):
    status = String(max_length=20, default="ready")
    priority = Integer(default=0)
    locked_by = String(max_length=50)
    locked_until = DateTime()


@pytest.fixture(autouse=True)
def setup(test_domain):
    test_domain.register(Job)
    test_domain.init(traverse=False)
    return test_domain


@pytest.fixture
def dao(test_domain):
    return test_domain.repository_for(Job)._dao


def _seed(test_domain, count, status="ready"):
    repo = test_domain.repository_for(Job)
    jobs = []
    for i in range(count):
        job = Job(status=status, priority=i)
        repo.add(job)
        jobs.append(job)
    return jobs


def _ready() -> Q:
    return Q(status="ready")


CLAIM = {"status": "claimed", "locked_by": "worker-A"}


class TestClaimContract:
    def test_claims_up_to_limit_and_returns_post_claim_state(self, test_domain, dao):
        _seed(test_domain, 5)

        claimed = dao.claim(_ready(), CLAIM, limit=3)

        assert len(claimed) == 3
        for job in claimed:
            assert job.status == "claimed"
            assert job.locked_by == "worker-A"

    def test_claim_is_persisted(self, test_domain, dao):
        _seed(test_domain, 2)

        claimed = dao.claim(_ready(), CLAIM, limit=10)
        assert len(claimed) == 2

        repo = test_domain.repository_for(Job)
        for job in claimed:
            assert repo.get(job.id).status == "claimed"

    def test_orders_by_key(self, test_domain, dao):
        _seed(test_domain, 5)

        claimed = dao.claim(_ready(), CLAIM, limit=3, order_by="-priority")

        priorities = [job.priority for job in claimed]
        assert priorities == sorted(priorities, reverse=True)

    def test_non_positive_limit_claims_nothing(self, test_domain, dao):
        _seed(test_domain, 3)

        assert dao.claim(_ready(), CLAIM, limit=0) == []
        assert dao.claim(_ready(), CLAIM, limit=-5) == []

    def test_second_claim_skips_already_claimed_rows(self, test_domain, dao):
        _seed(test_domain, 4)

        first = dao.claim(_ready(), CLAIM, limit=10)
        assert len(first) == 4

        # The first claim set every row to ``claimed``, so the criteria match none.
        second = dao.claim(_ready(), CLAIM, limit=10)
        assert second == []

    def test_only_matching_rows_are_claimed(self, test_domain, dao):
        _seed(test_domain, 2, status="ready")
        _seed(test_domain, 3, status="done")

        claimed = dao.claim(_ready(), CLAIM, limit=10)
        assert len(claimed) == 2
        assert all(job.status == "claimed" for job in claimed)

    def test_skips_rows_lost_to_a_concurrent_claimer(
        self, test_domain, dao, monkeypatch
    ):
        _seed(test_domain, 2)

        # Every guarded update reports zero rows, as when another worker claims
        # each row between the read and the write. Claim skips such a row.
        monkeypatch.setattr(dao, "_update_all_unlocked", lambda criteria, values: 0)

        claimed = dao.claim(_ready(), CLAIM, limit=10)
        assert claimed == []

    def test_stale_candidates_already_claimed_are_not_claimed_again(
        self, test_domain, dao, monkeypatch
    ):
        _seed(test_domain, 3)
        stale = _read_claim_candidates(dao, _ready(), 10, 0, ())
        assert len(stale) == 3

        assert len(dao.claim(_ready(), CLAIM, limit=10)) == 3

        # Hand the second claim the candidate list read before the first claim.
        monkeypatch.setattr(
            dao_module, "_read_claim_candidates", lambda *args, **kwargs: stale
        )
        second = dao.claim(
            _ready(), {"status": "claimed", "locked_by": "worker-B"}, limit=10
        )

        # Each row's update checks ``criteria`` again, so the stale candidates
        # give the second worker no row.
        assert second == []
        repo = test_domain.repository_for(Job)
        assert {repo.get(job.id).locked_by for job in stale} == {"worker-A"}


class TestClaimConcurrency:
    def test_no_double_claim_under_contention(self, test_domain):
        total = 40
        n_workers = 8
        _seed(test_domain, total)

        start = threading.Barrier(n_workers, timeout=10)
        results: dict[int, list] = {i: [] for i in range(n_workers)}

        def worker(idx: int) -> None:
            ctx = test_domain.domain_context()
            ctx.push()
            try:
                dao = test_domain.repository_for(Job)._dao
                start.wait()
                while True:
                    claimed = dao.claim(
                        Q(status="ready"),
                        {"status": "claimed", "locked_by": f"worker-{idx}"},
                        limit=3,
                    )
                    if not claimed:
                        break
                    results[idx].extend(job.id for job in claimed)
            finally:
                ctx.pop()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
            assert not t.is_alive(), "worker thread did not finish in time"

        all_ids = [job_id for ids in results.values() for job_id in ids]
        assert len(all_ids) == total
        assert len(set(all_ids)) == total
