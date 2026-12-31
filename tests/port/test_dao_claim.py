"""``DAO.claim`` finds and claims rows in one atomic step for the outbox processor.

These tests run on the in-memory adapter. The SQLAlchemy ``FOR UPDATE SKIP
LOCKED`` path has its own tests under ``tests/adapters/database/``.
"""

import datetime
import threading

import pytest

from protean import Aggregate, Entity, UnitOfWork, invariant
from protean.exceptions import ValidationError
from protean.fields import field
from protean.infra import dao as dao_module
from protean.infra.dao import _read_claim_candidates
from protean.utils.query import Q


class Job(Aggregate):
    status: str = field(max_length=20, default="ready")
    priority: int = 0
    locked_by: str | None = field(max_length=50, default=None)
    locked_until: datetime.datetime | None = None


class Batch(Aggregate):
    status: str = field(max_length=20, default="open")
    parts: list["Part"] = field(default_factory=list)

    @invariant.post
    def closed_batch_has_two_parts(self):
        if self.status == "closed" and len(self.parts) != 2:
            raise ValidationError({"parts": ["are not two"]})


class Part(Entity, part_of=Batch):
    name: str | None = field(max_length=20, default=None)

    @invariant.post
    def part_is_not_scrap(self):
        if self.name == "scrap":
            raise ValidationError({"name": ["is scrap"]})


class Ticket(Aggregate):
    status: str = field(max_length=20, default="open")
    frozen: bool = False

    @invariant.pre
    def frozen_ticket_does_not_change(self):
        if self.frozen:
            raise ValidationError({"frozen": ["cannot change"]})

    @invariant.post
    def ticket_is_not_lost(self):
        if self.status == "lost":
            raise ValidationError({"status": ["is lost"]})


@pytest.fixture(autouse=True)
def setup(test_domain):
    for element in (Job, Batch, Part, Ticket):
        test_domain.register(element)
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


class TestClaimWithUnsavedChildren:
    """A claim checks the children the Unit of Work holds, saved or not."""

    CLOSE = {"status": "closed"}

    @pytest.fixture
    def batches(self, test_domain):
        repo = test_domain.repository_for(Batch)
        repo.add(Batch(id="b1", parts=[Part(name="one")]))
        repo.add(Batch(id="b2", parts=[Part(name="one"), Part(name="two")]))
        return repo

    def test_an_unsaved_child_satisfies_the_invariant(self, batches):
        uow = UnitOfWork()
        uow.start()
        batch = batches.get("b1")
        batch.parts.append(Part(name="two"))

        (claimed,) = batches._dao.claim(Q(id="b1"), self.CLOSE, limit=1)

        assert claimed is batch
        assert claimed.status == "closed"
        assert [part.name for part in claimed.parts] == ["one", "two"]
        uow.rollback()

    def test_an_unsaved_removal_breaks_the_invariant(self, batches):
        with UnitOfWork():
            batch = batches.get("b2")
            batch.parts.remove(batch.parts[0])
            version = batch._version

            with pytest.raises(ValidationError) as err:
                batches._dao.claim(Q(id="b2"), self.CLOSE, limit=1)

            assert err.value.messages == {"parts": ["are not two"]}
            assert (batch.status, batch._version) == ("open", version)
            assert len(batch.parts) == 1
            batches.add(batch)

        stored = batches.get("b2")
        assert (stored.status, len(stored.parts)) == ("open", 1)

    def test_a_lost_race_leaves_the_entity_unchanged(self, batches, monkeypatch):
        dao = batches._dao
        monkeypatch.setattr(dao, "_update_all_unlocked", lambda criteria, values: 0)
        with UnitOfWork():
            batch = batches.get("b1")
            batch.parts.append(Part(name="two"))

            assert dao.claim(Q(id="b1"), self.CLOSE, limit=1) == []

            assert batch.status == "open"
            assert [part.name for part in batch.parts] == ["one", "two"]

    def test_a_child_loaded_on_its_own_runs_no_invariants(self, test_domain, batches):
        parts = test_domain.repository_for(Part)._dao

        (claimed,) = parts.claim(Q(batch_id="b1"), {"name": "scrap"}, limit=1)

        assert claimed.name == "scrap"


class TestClaimRunsOnlyPostInvariants:
    @pytest.fixture
    def tickets(self, test_domain):
        repo = test_domain.repository_for(Ticket)
        repo.add(Ticket(id="t1", frozen=True))
        return repo

    def test_a_pre_invariant_does_not_refuse_a_claim(self, tickets):
        with pytest.raises(ValidationError) as err:
            tickets.get("t1").status = "claimed"
        assert err.value.messages == {"frozen": ["cannot change"]}

        (claimed,) = tickets._dao.claim(Q(id="t1"), {"status": "claimed"}, limit=1)

        assert claimed.status == "claimed"
        assert tickets.get("t1").status == "claimed"

    def test_a_post_invariant_refuses_a_claim(self, tickets):
        with pytest.raises(ValidationError) as err:
            tickets._dao.claim(Q(id="t1"), {"status": "lost"}, limit=1)

        assert err.value.messages == {"status": ["is lost"]}
        assert tickets.get("t1").status == "open"
