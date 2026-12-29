"""``SADAO.claim`` claims rows in one ``FOR UPDATE SKIP LOCKED`` statement.

``DAO.claim`` runs it because the PostgreSQL provider declares ``NATIVE_CLAIM``.
The generic claim tests cover the claim contract.
"""

import datetime
import threading

import pytest

from protean import Aggregate, DatabaseModel
from protean.fields import field
from protean.integrations.pytest import assert_query_count
from protean.port.dao import HoldBack
from protean.utils.query import Q
from tests.shared import provider_adapter


class ClaimJob(Aggregate):
    status: str = field(max_length=20, default="ready")
    priority: int = 0
    locked_by: str | None = field(max_length=50, default=None)
    locked_until: datetime.datetime | None = None


# This module leaves its table in place. Under the default name, the generic
# claim tests would reuse the table and its uuid identity for their string
# identity.
class ClaimJobModel(DatabaseModel, part_of=ClaimJob, schema_name="pg_claim_job"):
    pass


@pytest.fixture
def claim_domain(test_domain):
    test_domain.register(ClaimJob)
    test_domain.register(ClaimJobModel)
    test_domain.init(traverse=False)
    # Reading the DAO registers ClaimJob's table in the provider metadata, which
    # has to happen before create_all(). create_all() is idempotent. The autouse
    # data-reset fixture clears rows between tests, so the table stays in place.
    # Dropping it here would race the DELETE of that reset.
    dao = test_domain.repository_for(ClaimJob)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    # Rows persist across tests in this module, because the tests share the table
    # and never drop it.
    dao.delete_all()
    yield test_domain


class KeyedClaimJob(Aggregate):
    status: str = field(max_length=20, default="ready")
    key: str | None = field(max_length=20, default=None)
    seq: int


class KeyedClaimJobModel(
    DatabaseModel,
    part_of=KeyedClaimJob,
    schema_name="pg_keyed_claim_job",
):
    pass


@pytest.fixture
def keyed_claim_domain(test_domain):
    test_domain.register(KeyedClaimJob)
    test_domain.register(KeyedClaimJobModel)
    test_domain.init(traverse=False)
    dao = test_domain.repository_for(KeyedClaimJob)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    dao.delete_all()
    yield test_domain


class MarkedClaimJob(Aggregate):
    status: str = field(max_length=20, default="ready")
    marks: set[str] = field(default_factory=set)


class MarkedClaimJobModel(
    DatabaseModel,
    part_of=MarkedClaimJob,
    schema_name="pg_marked_claim_job",
):
    pass


@pytest.fixture
def marked_claim_domain(test_domain):
    test_domain.register(MarkedClaimJob)
    test_domain.register(MarkedClaimJobModel)
    test_domain.init(traverse=False)
    dao = test_domain.repository_for(MarkedClaimJob)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    dao.delete_all()
    yield test_domain


def _seed(domain, count, status="ready"):
    repo = domain.repository_for(ClaimJob)
    for i in range(count):
        repo.add(ClaimJob(status=status, priority=i))


@pytest.mark.postgresql
class TestPostgresClaim:
    def test_claim_is_one_update_returning_statement(self, claim_domain):
        _seed(claim_domain, 4)
        dao = claim_domain.repository_for(ClaimJob)._dao
        engine = provider_adapter(claim_domain, "default")._engine

        with assert_query_count(1, engine) as statements:
            claimed = dao.claim(
                Q(status="ready"),
                {"status": "claimed", "locked_by": "w1"},
                limit=2,
                order_by="-priority",
            )

        assert [j.priority for j in claimed] == [3, 2]
        assert "UPDATE" in statements[0]
        assert "RETURNING" in statements[0]

    def test_held_back_claim_is_one_update_returning_statement(
        self, keyed_claim_domain
    ):
        repo = keyed_claim_domain.repository_for(KeyedClaimJob)
        repo.add(KeyedClaimJob(key="k1", seq=0, status="failed"))
        repo.add(KeyedClaimJob(key="k1", seq=1))
        repo.add(KeyedClaimJob(key="k2", seq=2))
        dao = repo._dao
        engine = provider_adapter(keyed_claim_domain, "default")._engine

        with assert_query_count(1, engine) as statements:
            claimed = dao.claim(
                Q(status="ready"),
                {"status": "claimed"},
                limit=10,
                order_by=["seq"],
                hold_back=HoldBack(
                    group_by=("key",),
                    applies=Q(key__isnull=False),
                    holds=Q(status__in=["ready", "claimed", "failed"]),
                    order=("seq",),
                    lane_of=lambda row: None if row.key is None else 0,
                ),
            )

        assert [(j.key, j.seq) for j in claimed] == [("k2", 2)]
        assert "UPDATE" in statements[0]
        assert "RETURNING" in statements[0]

    def test_an_exact_filter_finds_a_row_claimed_with_a_list_for_a_set_field(
        self, marked_claim_domain
    ):
        repo = marked_claim_domain.repository_for(MarkedClaimJob)
        job = MarkedClaimJob()
        repo.add(job)
        repo.add(MarkedClaimJob(status="done", marks={"a"}))
        dao = repo._dao
        engine = provider_adapter(marked_claim_domain, "default")._engine

        with assert_query_count(1, engine):
            [claimed] = dao.claim(
                Q(status="ready"),
                {"status": "claimed", "marks": ["b", "a", "b"]},
                limit=1,
            )

        assert claimed.marks == {"a", "b"}
        found = dao.query.filter(marks={"a", "b"}).all().items
        assert [row.id for row in found] == [job.id]

    def test_skip_locked_prevents_double_claim_under_contention(self, claim_domain):
        total = 20
        _seed(claim_domain, total)

        n_workers = 2  # The PostgreSQL test pool is small: pool_size=1, overflow=2.
        start = threading.Barrier(n_workers, timeout=15)
        results: dict[int, list] = {i: [] for i in range(n_workers)}

        def worker(idx: int) -> None:
            ctx = claim_domain.domain_context()
            ctx.push()
            try:
                dao = claim_domain.repository_for(ClaimJob)._dao
                start.wait()
                while True:
                    claimed = dao.claim(
                        Q(status="ready"),
                        {"status": "claimed", "locked_by": f"w{idx}"},
                        limit=3,
                    )
                    if not claimed:
                        break
                    results[idx].extend(j.id for j in claimed)
            finally:
                ctx.pop()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
            assert not t.is_alive()

        all_ids = [jid for ids in results.values() for jid in ids]
        assert len(all_ids) == total
        assert len(set(all_ids)) == total
