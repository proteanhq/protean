import datetime
import itertools

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.fields import FieldSpec, field
from protean.infra import dao as dao_module
from protean.port.dao import HoldBack
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q
from tests.shared import provider_adapter


class ClaimJob(Aggregate):
    status: str = field(max_length=20, default="ready")
    priority: int = 0
    locked_by: str | None = field(max_length=50, default=None)
    locked_until: datetime.datetime | None = None


class IntKeyedJob(Aggregate):
    job_id = FieldSpec(str, field_kind="auto", identifier=True)
    status: str = field(max_length=20, default="ready")
    key: str | None = field(max_length=20, default=None)
    seq: int


@pytest.fixture
def claim_domain(test_domain):
    test_domain.register(ClaimJob)
    test_domain.init(traverse=False)
    # Accessing the DAO registers the table in the provider metadata, so it
    # comes before ``create_all()``. The fixture never drops the table, because
    # a drop would race the DELETE of the autouse data-reset fixture.
    dao = test_domain.repository_for(ClaimJob)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    # Rows persist between the tests in this module.
    dao.delete_all()
    yield test_domain


def _seed(domain, count, status="ready"):
    repo = domain.repository_for(ClaimJob)
    for i in range(count):
        repo.add(ClaimJob(status=status, priority=i))


@pytest.mark.sqlite
class TestSqliteClaim:
    def test_claim_takes_the_portable_path(self, claim_domain, monkeypatch):
        """SQLite has no row locking and no ``SKIP LOCKED``, so ``claim`` takes the portable path.

        The portable path is safe because SQLite runs one writer at a time. The
        generic claim tests cover the claim contract.
        """
        _seed(claim_domain, 3)
        dao = claim_domain.repository_for(ClaimJob)._dao
        assert DatabaseCapabilities.NATIVE_CLAIM not in dao.provider.capabilities

        portable_calls = []
        original = dao_module.portable_claim

        def spy(*args, **kwargs):
            portable_calls.append(True)
            return original(*args, **kwargs)

        def fail(*args, **kwargs):
            raise AssertionError("claim must not run without NATIVE_CLAIM")

        monkeypatch.setattr(dao_module, "portable_claim", spy)
        monkeypatch.setattr(dao._adapter, "claim", fail)

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed", "locked_by": "w1"},
            limit=2,
            order_by="-priority",
        )

        assert [j.priority for j in claimed] == [2, 1]
        assert portable_calls == [True]


@pytest.mark.sqlite
class TestSqliteClaimHoldBackWithIntegerIdentity:
    @pytest.fixture
    def domain(self):
        ids = itertools.count(1)
        domain = Domain(
            name="IntegerIdentityClaim",
            config={
                "databases": {
                    "default": {
                        "provider": "sqlite",
                        "database_uri": "sqlite:///:memory:",
                    }
                },
                "identity_type": "integer",
                "identity_strategy": "function",
            },
            identity_function=lambda: next(ids),
        )
        try:
            domain.register(IntKeyedJob)
            domain.init(traverse=False)
            yield domain
        finally:
            domain.close()

    def test_a_lost_claim_on_an_earlier_row_holds_the_rest_of_its_key(
        self, domain, monkeypatch
    ):
        # An integer column hands ``only()`` records an ``int`` id, while the
        # entity's field holds a ``str`` one.
        with domain.domain_context():
            repo = domain.repository_for(IntKeyedJob)
            dao = repo._dao
            provider = provider_adapter(domain, "default")
            provider._metadata.create_all(provider._engine)
            head = IntKeyedJob(seq=0, key="k1")
            repo.add(head)
            repo.add(IntKeyedJob(seq=1, key="k1"))
            other = IntKeyedJob(seq=2, key="k2")
            repo.add(other)

            update_all = dao._update_all_unlocked

            def another_worker_takes_the_head(criteria, values):
                # Another worker claims the head row between this call's read
                # and its guarded update, so the update matches no row.
                if f"('job_id', '{head.job_id}')" in str(criteria):
                    return 0
                return update_all(criteria, values)

            monkeypatch.setattr(
                dao, "_update_all_unlocked", another_worker_takes_the_head
            )

            claimed = dao.claim(
                Q(status="ready"),
                {"status": "claimed"},
                limit=10,
                order_by=["seq"],
                hold_back=HoldBack(
                    group_by=("key",),
                    applies=Q(key__isnull=False),
                    holds=Q(status__in=["ready", "claimed"]),
                    order=("seq",),
                    lane_of=lambda row: None if row.key is None else 0,
                ),
            )

        assert [job.job_id for job in claimed] == [other.job_id]
