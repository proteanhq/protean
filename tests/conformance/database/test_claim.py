"""Run each claim test on the providers that have its capability.

The single-worker tests run on the memory and SQL providers. The
no-double-claim tests need real database-level atomicity, so they run on SQL
only. Elasticsearch has neither capability. It reports a lost race as a version
conflict, so Protean does not support it as a store for concurrent claims.
These rules come from the claim contract (ADR-0013) and the conformance tiers
(ADR-0023).
"""

import dataclasses
import threading
import time
from collections.abc import Callable

import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    Event,
    Projection,
    ValueObject,
    invariant,
)
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.infra import dao as dao_module
from protean.port.dao import HoldBack
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class ClaimJob(Aggregate):
    status: str = field(max_length=20, default="ready")
    priority: int = 0
    seq: int | None = None
    locked_by: str | None = field(max_length=50, default=None)


class KeyedJob(Aggregate):
    status: str = field(max_length=20, default="ready")
    key: str | None = field(max_length=20, default=None)
    priority: int = 0
    seq: int


class Lease(ValueObject):
    owner: str | None = field(max_length=20, default=None)
    reason: str | None = field(max_length=20, default=None)


class KeyedBatch(Aggregate):
    status: str = field(max_length=20, default="ready")
    key: str | None = field(max_length=20, default=None)
    seq: int
    lease: Lease | None = None
    tags: list[str] = field(default_factory=list)
    parts: list["BatchPart"] = field(default_factory=list)

    @invariant.post
    def a_claimed_batch_has_two_parts(self):
        if self.status == "claimed" and len(self.parts) != 2:
            raise ValidationError({"parts": ["are not two"]})

    @invariant.post
    def a_claimed_batch_with_the_announced_key_raises_an_event(self):
        if self.status == "claimed" and self.key == "announced":
            self.raise_(BatchOpened(batch_id=self.id))


class BatchPart(Entity, part_of=KeyedBatch):
    name: str | None = field(max_length=20, default=None)


class BatchOpened(Event, part_of=KeyedBatch):
    batch_id: str


class ClaimJobView(Projection):
    job_id: str = auto(identifier=True)
    status: str = field(max_length=20, default="ready")
    attempts: int = field(min_value=0, default=0)


# Its own table name: a local database can still hold a uuid-keyed
# ``claim_job`` table that older checkouts of the PostgreSQL claim test
# created and never dropped. Reusing it fails on psycopg 3.
class ClaimJobModel(DatabaseModel, part_of=ClaimJob, schema_name="generic_claim_job"):
    pass


class KeyedJobModel(DatabaseModel, part_of=KeyedJob, schema_name="generic_keyed_job"):
    pass


class ClaimJobViewModel(
    DatabaseModel,
    part_of=ClaimJobView,
    schema_name="generic_claim_job_view",
):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(ClaimJob)
    test_domain.register(ClaimJobModel)
    test_domain.register(KeyedJob)
    test_domain.register(KeyedJobModel)
    test_domain.register(KeyedBatch)
    test_domain.register(BatchPart)
    test_domain.register(BatchOpened)
    test_domain.register(ClaimJobView)
    test_domain.register(ClaimJobViewModel)
    test_domain.init(traverse=False)


def _seed(test_domain, count, status="ready"):
    repo = test_domain.repository_for(ClaimJob)
    for i in range(count):
        repo.add(ClaimJob(status=status, priority=i))


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestClaimConformance:
    def test_claimed_rows_return_in_post_claim_state(self, test_domain):
        _seed(test_domain, 5)
        dao = test_domain.repository_for(ClaimJob)._dao

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed", "locked_by": "w1"},
            limit=10,
        )

        assert len(claimed) == 5
        assert all(j.status == "claimed" and j.locked_by == "w1" for j in claimed)

    def test_claim_is_durable_and_second_claim_finds_nothing(self, test_domain):
        _seed(test_domain, 3)
        repo = test_domain.repository_for(ClaimJob)
        dao = repo._dao

        claimed = dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10)
        assert len(claimed) == 3

        # The claim is committed the moment ``claim`` returns.
        for job in claimed:
            assert repo.get(job.id).status == "claimed"

        # No eligible rows remain, so a second worker claims nothing.
        assert dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10) == []

    def test_criteria_restricts_eligible_rows(self, test_domain):
        _seed(test_domain, 3, status="ready")
        _seed(test_domain, 2, status="done")
        dao = test_domain.repository_for(ClaimJob)._dao

        claimed = dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10)

        assert len(claimed) == 3
        assert all(j.status == "claimed" for j in claimed)
        assert dao.query.filter(status="done").count() == 2

    def test_limit_and_order_by_select_the_top_rows(self, test_domain):
        _seed(test_domain, 6)
        dao = test_domain.repository_for(ClaimJob)._dao

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=3,
            order_by="-priority",
        )

        assert [j.priority for j in claimed] == [5, 4, 3]

    def test_list_order_by_applies_every_key_in_its_direction(self, test_domain):
        repo = test_domain.repository_for(ClaimJob)
        # Inserted so that neither insertion order nor a priority-only sort
        # gives the expected result.
        for priority, seq in [(0, 2), (1, 1), (0, 0), (1, 0), (0, 1), (1, 2)]:
            repo.add(ClaimJob(priority=priority, seq=seq))
        dao = repo._dao

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=10,
            order_by=["-priority", "seq"],
        )

        assert [(j.priority, j.seq) for j in claimed] == [
            (1, 0),
            (1, 1),
            (1, 2),
            (0, 0),
            (0, 1),
            (0, 2),
        ]

    def test_list_order_by_with_limit_claims_the_top_rows(self, test_domain):
        repo = test_domain.repository_for(ClaimJob)
        for priority, seq in [(0, 2), (1, 1), (0, 0), (1, 0), (0, 1), (1, 2)]:
            repo.add(ClaimJob(priority=priority, seq=seq))
        dao = repo._dao

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=4,
            order_by=["-priority", "seq"],
        )

        assert [(j.priority, j.seq) for j in claimed] == [
            (1, 0),
            (1, 1),
            (1, 2),
            (0, 0),
        ]
        left = dao.query.filter(status="ready").all().items
        assert sorted((j.priority, j.seq) for j in left) == [(0, 1), (0, 2)]

    def test_null_sorts_first_on_a_descending_key(self, test_domain):
        repo = test_domain.repository_for(ClaimJob)
        for priority, seq in [(0, 1), (1, None), (0, None), (1, 2), (0, 2)]:
            repo.add(ClaimJob(priority=priority, seq=seq))
        dao = repo._dao
        expected = [(0, None), (1, None), (0, 2), (1, 2), (0, 1)]
        listed = (
            dao.query.filter(status="ready").order_by(["-seq", "priority"]).all().items
        )

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=10,
            order_by=["-seq", "priority"],
        )

        assert [(j.priority, j.seq) for j in listed] == expected
        assert [(j.priority, j.seq) for j in claimed] == expected

    def test_null_sorts_last_on_an_ascending_key(self, test_domain):
        repo = test_domain.repository_for(ClaimJob)
        for priority, seq in [(1, None), (0, 1), (0, None), (1, 0)]:
            repo.add(ClaimJob(priority=priority, seq=seq))
        dao = repo._dao
        expected = [(1, 0), (0, 1), (0, None), (1, None)]
        listed = (
            dao.query.filter(status="ready").order_by(["seq", "priority"]).all().items
        )

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=3,
            order_by=["seq", "priority"],
        )

        assert [(j.priority, j.seq) for j in listed] == expected
        assert [(j.priority, j.seq) for j in claimed] == expected[:3]

    def test_non_positive_limit_claims_nothing(self, test_domain):
        _seed(test_domain, 3)
        dao = test_domain.repository_for(ClaimJob)._dao

        assert dao.claim(Q(status="ready"), {"status": "claimed"}, 0) == []
        assert dao.claim(Q(status="ready"), {"status": "claimed"}, -1) == []
        assert dao.query.filter(status="ready").count() == 3


def _run_in_threads(
    target: Callable[[int], None], n_workers: int, join_timeout: float
) -> None:
    """Run ``target(idx)`` in ``n_workers`` threads and check that each one ends."""
    threads = [threading.Thread(target=target, args=(i,)) for i in range(n_workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=join_timeout)
        assert not t.is_alive()


def _drain_claims(
    test_domain,
    idx: int,
    start: threading.Barrier,
    claimed_ids: list,
    errors: list[Exception],
) -> None:
    """Claim ready rows as worker ``idx`` until none are left, recording their ids."""
    ctx = test_domain.domain_context()
    ctx.push()
    try:
        dao = test_domain.repository_for(ClaimJob)._dao
        start.wait()
        while True:
            claimed = dao.claim(
                Q(status="ready"),
                {"status": "claimed", "locked_by": f"w{idx}"},
                limit=3,
            )
            if not claimed:
                break
            claimed_ids.extend(j.id for j in claimed)
    except Exception as exc:
        errors.append(exc)
    finally:
        ctx.pop()


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestClaimNoDoubleClaim:
    """Run on PostgreSQL, SQLite and MSSQL, which each keep a row from a second claim.

    PostgreSQL uses ``FOR UPDATE SKIP LOCKED``, SQLite serializes writers, and
    MSSQL re-evaluates the portable guarded ``UPDATE ... WHERE`` under row-lock
    contention.
    """

    def test_no_double_claim_under_contention(self, test_domain):
        total = 20
        _seed(test_domain, total)

        n_workers = 2  # The SQL test pools are small, such as pool_size=1, overflow=2.
        start = threading.Barrier(n_workers, timeout=15)
        results: dict[int, list] = {i: [] for i in range(n_workers)}
        errors: list[Exception] = []

        _run_in_threads(
            lambda idx: _drain_claims(test_domain, idx, start, results[idx], errors),
            n_workers,
            join_timeout=20,
        )

        # A worker that died by raising would leave the other to drain every
        # row, and the count would pass with the crash hidden.
        assert not errors, f"worker(s) raised during claim: {errors}"

        all_ids = [jid for ids in results.values() for jid in ids]
        assert len(all_ids) == total
        assert len(set(all_ids)) == total


# A "ready" or "failed" row has not finished, and neither has one another call
# claimed, so all three hold the later rows of their key.
HOLD_BY_KEY = HoldBack(
    group_by=("key",),
    applies=Q(key__isnull=False),
    holds=Q(status__in=["ready", "failed", "claimed"]),
    order=("seq",),
    lane_of=lambda row: None if row.key is None else 0,
)

# The same grouping, split into a high-priority lane and a low-priority one.
HOLD_BY_KEY_AND_LANE = HoldBack(
    group_by=HOLD_BY_KEY.group_by,
    applies=HOLD_BY_KEY.applies,
    holds=HOLD_BY_KEY.holds,
    order=HOLD_BY_KEY.order,
    lane_of=lambda row: None if row.key is None else int(row.priority < 5),
    lanes=(Q(priority__gte=5), Q(priority__lt=5)),
)


def _row(
    label: str, seq: int, key: str | None, status: str = "ready", priority: int = 0
) -> tuple[str, int, str | None, str, int]:
    return (label, seq, key, status, priority)


def _keyed(test_domain, *rows: tuple[str, int, str | None, str, int]) -> None:
    repo = test_domain.repository_for(KeyedJob)
    for label, seq, key, status, priority in rows:
        repo.add(KeyedJob(id=label, seq=seq, key=key, status=status, priority=priority))


def _skip_if_native_claim(test_domain) -> None:
    dao = test_domain.repository_for(KeyedJob)._dao
    if DatabaseCapabilities.NATIVE_CLAIM in dao.provider.capabilities:
        pytest.skip(
            "a NATIVE_CLAIM provider claims in one statement, with no guarded update"
        )


def _claim_keyed(test_domain, hold_back=HOLD_BY_KEY, limit=10):
    dao = test_domain.repository_for(KeyedJob)._dao
    claimed = dao.claim(
        Q(status="ready"),
        {"status": "claimed"},
        limit=limit,
        order_by=["-priority", "seq"],
        hold_back=hold_back,
    )
    return [job.id for job in claimed]


def _key_rows(key: str, seqs: range, prefix: str | None = None) -> list[tuple]:
    return [_row(f"{prefix or key}-{n}", n, key) for n in seqs]


# One case per cell of what the hold-back claim decides over: whether the
# candidate is grouped, how an earlier row relates to it (same key, another
# key, a key that differs only in case, another lane), that row's state
# (claimable now, unfinished outside the criteria, claimed by another call,
# finished), whether claim order and commit order agree, and how the limit
# compares with the group and with the default query limit of 100. Rows are
# ``(label, seq, key, status, priority)``, and the claim takes "ready" rows in
# ``-priority, seq`` order.
HOLD_BACK_CASES = [
    pytest.param(
        [_row("b", 1, "k1"), _row("a", 0, "k1", "failed")],
        None,
        10,
        ["b"],
        id="no-hold-back-an-unfinished-earlier-row-holds-nothing",
    ),
    pytest.param(
        [_row("a", 0, None, "failed"), _row("b", 1, None)],
        HOLD_BY_KEY,
        10,
        ["b"],
        id="ungrouped-an-unfinished-earlier-row-holds-nothing",
    ),
    pytest.param(
        [_row("a", 0, "k1")],
        HOLD_BY_KEY,
        10,
        ["a"],
        id="grouped-with-no-earlier-row",
    ),
    pytest.param(
        [_row("c", 2, "k1"), _row("b", 1, "k1"), _row("a", 0, "k1")],
        HOLD_BY_KEY,
        10,
        ["a", "b", "c"],
        id="earlier-claimable-rows-are-claimed-together",
    ),
    pytest.param(
        [_row("b", 1, "k1"), _row("a", 0, "k1", "failed")],
        HOLD_BY_KEY,
        10,
        [],
        id="earlier-row-outside-the-criteria-holds",
    ),
    pytest.param(
        [_row("a", 0, "k1", "claimed"), _row("b", 1, "k1")],
        HOLD_BY_KEY,
        10,
        [],
        id="earlier-row-claimed-by-another-call-holds",
    ),
    pytest.param(
        [_row("b", 1, "k1"), _row("a", 0, "k1", "done")],
        HOLD_BY_KEY,
        10,
        ["b"],
        id="earlier-finished-row-holds-nothing",
    ),
    pytest.param(
        [_row("a", 0, "k1"), _row("b", 1, "k1", "failed"), _row("c", 2, "k1")],
        HOLD_BY_KEY,
        10,
        ["a"],
        id="unfinished-row-in-the-middle-holds-the-rest",
    ),
    pytest.param(
        [_row("a", 0, "k1", priority=1), _row("b", 1, "k1", priority=2)],
        HOLD_BY_KEY,
        10,
        ["a"],
        id="earlier-row-with-lower-priority-goes-first",
    ),
    pytest.param(
        [_row("a", 0, "k1", priority=2), _row("b", 1, "k1", priority=1)],
        HOLD_BY_KEY,
        10,
        ["a", "b"],
        id="earlier-row-with-higher-priority-goes-first",
    ),
    pytest.param(
        [
            _row("k1-b", 1, "k1"),
            _row("k1-a", 0, "k1", "failed"),
            _row("k2-a", 2, "k2"),
            _row("none-a", 3, None),
        ],
        HOLD_BY_KEY,
        10,
        ["k2-a", "none-a"],
        id="other-keys-and-ungrouped-rows-keep-flowing",
    ),
    pytest.param(
        [_row("upper-a", 0, "ACME", "failed"), _row("lower-a", 1, "acme")],
        HOLD_BY_KEY,
        10,
        ["lower-a"],
        id="keys-that-differ-only-in-case-are-separate",
    ),
    pytest.param(
        [
            _row("low-a", 0, "k1", "failed"),
            _row("low-b", 1, "k1"),
            _row("high-b", 2, "k1", priority=10),
        ],
        HOLD_BY_KEY_AND_LANE,
        10,
        ["high-b"],
        id="rows-in-different-lanes-are-separate",
    ),
    pytest.param(
        [_row("high-a", 0, "k1", "failed", 10), _row("high-b", 1, "k1", priority=7)],
        HOLD_BY_KEY_AND_LANE,
        10,
        [],
        id="rows-in-the-same-lane-hold",
    ),
    pytest.param(
        [_row("a", 0, "k1"), _row("b", 1, "k1"), _row("c", 2, "k1")],
        HOLD_BY_KEY,
        2,
        ["a", "b"],
        id="limit-smaller-than-the-group",
    ),
    pytest.param(
        [
            _row("k1-0", 0, "k1", "failed"),
            *_key_rows("k1", range(1, 6)),
            *_key_rows("k2", range(10, 12)),
        ],
        HOLD_BY_KEY,
        2,
        ["k2-10", "k2-11"],
        id="held-backlog-past-the-limit-does-not-starve-other-keys",
    ),
    pytest.param(
        [
            _row("k1-0", 0, "k1", "failed"),
            _row("k1-1", 1, "k1"),
            *_key_rows("k2", range(2, 5)),
        ],
        HOLD_BY_KEY,
        2,
        ["k2-2", "k2-3"],
        id="limit-reached-partway-through-a-page",
    ),
    pytest.param(
        [_row("k1-0", 0, "k1", "failed"), *_key_rows("k1", range(1, 102))],
        HOLD_BY_KEY,
        101,
        [],
        id="page-past-the-default-query-limit-is-all-held",
    ),
    pytest.param(
        _key_rows("k1", range(120)),
        HOLD_BY_KEY,
        120,
        [f"k1-{n}" for n in range(120)],
        id="claims-past-the-default-query-limit-in-one-group",
    ),
]


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestClaimHoldBack:
    @pytest.mark.parametrize(
        ("rows", "hold_back", "limit", "expected"), HOLD_BACK_CASES
    )
    def test_claim_decides_each_case(
        self, test_domain, rows, hold_back, limit, expected
    ):
        _keyed(test_domain, *rows)

        assert _claim_keyed(test_domain, hold_back=hold_back, limit=limit) == expected

    def test_a_row_claimed_by_an_earlier_call_holds_the_later_row(self, test_domain):
        _keyed(test_domain, _row("a", 0, "k1"))
        assert _claim_keyed(test_domain) == ["a"]
        _keyed(test_domain, _row("b", 1, "k1"))

        assert _claim_keyed(test_domain) == []

    def test_no_statement_binds_a_parameter_per_claimed_row(self, test_domain):
        # SQL Server allows 2,100 bound parameters in one statement, so a claim
        # that binds one per row fails on a large batch.
        dao = test_domain.repository_for(KeyedJob)._dao
        engine = getattr(dao.provider._adapter, "_engine", None)
        if engine is None:
            pytest.skip("only a SQL adapter binds parameters")
        # SQLAlchemy is an optional extra, absent when only memory is tested.
        from sqlalchemy import event

        _keyed(test_domain, *_key_rows("k1", range(150)))
        _keyed(test_domain, *[_row(f"none-{n}", 200 + n, None) for n in range(150)])
        bound: list[int] = []

        def count_parameters(conn, cursor, statement, parameters, context, many):
            rows = parameters if many else [parameters]
            bound.extend(len(row) for row in rows)

        event.listen(engine, "before_cursor_execute", count_parameters)
        try:
            claimed = _claim_keyed(test_domain, limit=300)
        finally:
            event.remove(engine, "before_cursor_execute", count_parameters)

        assert len(claimed) == 300
        assert max(bound) < 50

    def test_rows_read_grow_with_the_batch_not_its_square(
        self, test_domain, monkeypatch
    ):
        # Checking each row of a key against the rows of that key claimed
        # before it must not read those rows back, or one key's batch of N
        # rows reads about N * N / 2 of them.
        dao = test_domain.repository_for(KeyedJob)._dao
        adapter_reads = (
            DatabaseCapabilities.NATIVE_CLAIM
            | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES
        )
        if adapter_reads & dao.provider.capabilities:
            pytest.skip("the adapter reads the candidates, not DAO.fetch")
        # Patched on the class: each repository_for call builds a new DAO.
        dao_cls = type(dao)
        _keyed(test_domain, *_key_rows("k1", range(150)))
        filter_rows = dao_cls.fetch
        rows_read: list[int] = []

        def counting_filter(self, *args, **kwargs):
            result = filter_rows(self, *args, **kwargs)
            rows_read.append(len(result.items))
            return result

        monkeypatch.setattr(dao_cls, "fetch", counting_filter)

        claimed = _claim_keyed(test_domain, limit=150)

        assert claimed == [f"k1-{n}" for n in range(150)]
        assert rows_read
        assert sum(rows_read) <= 2 * 150

    def test_a_lost_claim_on_an_earlier_row_holds_the_rest_of_its_key(
        self, test_domain, monkeypatch
    ):
        _skip_if_native_claim(test_domain)
        _keyed(test_domain, _row("a", 0, "k1"), _row("b", 1, "k1"), _row("c", 2, "k2"))
        dao = test_domain.repository_for(KeyedJob)._dao
        update_all = dao._update_all_unlocked

        def another_worker_takes_a(criteria, values):
            # Another worker claims "a" between this call's read and its
            # guarded update, so the update matches no row.
            if "'a'" in str(criteria):
                return 0
            return update_all(criteria, values)

        monkeypatch.setattr(dao, "_update_all_unlocked", another_worker_takes_a)

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=10,
            order_by=["seq"],
            hold_back=HOLD_BY_KEY,
        )

        assert [job.id for job in claimed] == ["c"]

    @pytest.mark.requires(DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES)
    def test_a_sql_page_leaves_out_the_rows_of_a_held_key(self, test_domain):
        dao = test_domain.repository_for(KeyedJob)._dao
        _keyed(test_domain, _row("k1-0", 0, "k1", "failed"))
        _keyed(test_domain, *_key_rows("k1", range(1, 6)))
        _keyed(test_domain, _row("k2-0", 10, "k2"))

        with dao.session_scope() as session:
            page = dao._adapter.claim_candidates(
                session, Q(status="ready"), 3, 0, ["seq"], HOLD_BY_KEY
            )

        assert [job.id for job in page] == ["k2-0"]

    @pytest.mark.requires(DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES)
    def test_a_held_back_claim_reads_pages_through_claim_candidates(
        self, test_domain, monkeypatch
    ):
        dao = test_domain.repository_for(KeyedJob)._dao
        if DatabaseCapabilities.NATIVE_CLAIM in dao.provider.capabilities:
            pytest.skip("a NATIVE_CLAIM provider claims in one statement")
        _keyed(test_domain, _row("k1-0", 0, "k1", "failed"))
        _keyed(test_domain, *_key_rows("k1", range(1, 6)))
        _keyed(test_domain, _row("k2-0", 10, "k2"))

        pages: list[list[str]] = []
        read_page = dao._adapter.claim_candidates

        def recording_read(*args, **kwargs):
            page = read_page(*args, **kwargs)
            pages.append([job.id for job in page])
            return page

        monkeypatch.setattr(dao._adapter, "claim_candidates", recording_read)

        claimed = dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=3,
            order_by=["seq"],
            hold_back=HOLD_BY_KEY,
        )

        assert [job.id for job in claimed] == ["k2-0"]
        assert pages
        assert ["k2-0"] in pages
        assert not any(job_id.startswith("k1") for page in pages for job_id in page)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestClaimDispatch:
    @pytest.mark.requires(DatabaseCapabilities.NATIVE_CLAIM)
    def test_a_native_claim_provider_runs_the_dao_claim(self, test_domain, monkeypatch):
        dao = test_domain.repository_for(ClaimJob)._dao
        _seed(test_domain, 4)

        def fail(*args, **kwargs):
            raise AssertionError("portable_claim must not run with NATIVE_CLAIM")

        monkeypatch.setattr(dao_module, "portable_claim", fail)
        calls: list[tuple] = []
        native_claim = dao._adapter.claim

        def recording_claim(
            session, criteria, claim_fields, limit, order_by, hold_back
        ):
            calls.append((limit, order_by, hold_back))
            return native_claim(
                session, criteria, claim_fields, limit, order_by, hold_back
            )

        monkeypatch.setattr(dao._adapter, "claim", recording_claim)

        claimed = dao.claim(
            Q(status="ready"), {"status": "claimed"}, limit=2, order_by="-priority"
        )

        assert [job.priority for job in claimed] == [3, 2]
        assert calls == [(2, ("-priority",), None)]

    def test_a_provider_without_native_claim_runs_the_portable_claim(
        self, test_domain, monkeypatch
    ):
        dao = test_domain.repository_for(ClaimJob)._dao
        if DatabaseCapabilities.NATIVE_CLAIM in dao.provider.capabilities:
            pytest.skip("this provider declares NATIVE_CLAIM")
        _seed(test_domain, 4)

        calls: list[tuple] = []
        portable = dao_module.portable_claim

        def recording_portable(dao, criteria, claim_fields, limit, order_by, hold_back):
            calls.append((limit, order_by, hold_back))
            return portable(dao, criteria, claim_fields, limit, order_by, hold_back)

        monkeypatch.setattr(dao_module, "portable_claim", recording_portable)

        claimed = dao.claim(
            Q(status="ready"), {"status": "claimed"}, limit=2, order_by="-priority"
        )

        assert [job.priority for job in claimed] == [3, 2]
        assert calls == [(2, ("-priority",), None)]


def _saved_twice(test_domain) -> ClaimJob:
    """Return a stored ``ClaimJob`` whose version is past the first write."""
    repo = test_domain.repository_for(ClaimJob)
    job = ClaimJob(status="ready")
    repo.add(job)
    job.priority = 1
    repo.add(job)
    return job


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
@pytest.mark.parametrize("hold_back", [None, HOLD_BY_KEY], ids=["plain", "held-back"])
class TestClaimInsideAUnitOfWork:
    """A claim works on the instance the Unit of Work holds."""

    @staticmethod
    def _batches(test_domain, *part_names):
        repo = test_domain.repository_for(KeyedBatch)
        parts = [BatchPart(name=name) for name in part_names]
        repo.add(KeyedBatch(id="b1", key="k1", seq=0, parts=parts))
        return repo

    @staticmethod
    def _claim(repo, hold_back):
        return repo._dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=10,
            order_by=["seq"],
            hold_back=hold_back,
        )

    def test_the_loaded_instance_takes_the_claim(self, test_domain, hold_back):
        batches = self._batches(test_domain, "one")
        uow = UnitOfWork()
        uow.start()
        try:
            batch = batches.get("b1")
            version = batch._version
            batch.parts.append(BatchPart(name="two"))

            (claimed,) = self._claim(batches, hold_back)

            assert claimed is batch
            assert batch.status == "claimed"
            assert batch._version == version + 1
            assert batch._next_version == batch._version + 1
            assert [part.name for part in batch.parts] == ["one", "two"]
        finally:
            uow.rollback()

    def test_the_claim_and_an_unsaved_child_commit_together(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one")
        with UnitOfWork():
            batch = batches.get("b1")
            batch.parts.append(BatchPart(name="two"))
            self._claim(batches, hold_back)
            batches.add(batch)

        stored = batches.get("b1")
        assert stored.status == "claimed"
        assert sorted(part.name for part in stored.parts) == ["one", "two"]

    def test_a_later_load_returns_the_claimed_instance(self, test_domain, hold_back):
        batches = self._batches(test_domain, "one", "two")

        with UnitOfWork():
            (claimed,) = self._claim(batches, hold_back)

            assert batches.get("b1") is claimed

    def test_a_later_load_returns_the_instance_held_before_the_claim(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one", "two")

        with UnitOfWork():
            batch = batches.get("b1")
            self._claim(batches, hold_back)

            assert batches.get("b1") is batch

    def test_an_unsaved_removal_refuses_the_claim(self, test_domain, hold_back):
        batches = self._batches(test_domain, "one", "two")

        with UnitOfWork():
            batch = batches.get("b1")
            version = batch._version
            batch.parts.remove(batch.parts[0])

            with pytest.raises(ValidationError) as err:
                self._claim(batches, hold_back)

            assert err.value.messages == {"parts": ["are not two"]}
            assert batch.status == "ready"
            assert batch._version == version

        stored = batches.get("b1")
        assert (stored.status, stored._version) == ("ready", version)

    def test_a_save_before_and_after_the_claim_commit_with_it(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one", "two")

        with UnitOfWork():
            batch = batches.get("b1")
            version = batch._version
            batch.seq = 5
            batches.add(batch)
            self._claim(batches, hold_back)
            batch.key = "k2"
            batches.add(batch)

        stored = batches.get("b1")
        assert (stored.seq, stored.status, stored.key) == (5, "claimed", "k2")
        # The first save, the claim and the second save each add one.
        assert stored._version == batch._version == version + 3

    def test_a_claim_on_one_attribute_of_a_value_object_keeps_unsaved_changes(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one", "two")
        batch = batches.get("b1")
        batch.lease = Lease(owner="old", reason="stored")
        batches.add(batch)

        with UnitOfWork():
            batch = batches.get("b1")
            batch.lease = Lease(owner="old", reason="mine")

            batches._dao.claim(
                Q(status="ready"),
                {"status": "claimed", "lease__owner": "w1"},
                limit=10,
                order_by=["seq"],
                hold_back=hold_back,
            )

            assert batch.lease == Lease(owner="w1", reason="mine")
            batches.add(batch)

        assert batches.get("b1").lease == Lease(owner="w1", reason="mine")

    def test_a_claim_reads_an_iterator_once_for_the_row_and_the_instance(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one", "two")

        with UnitOfWork():
            batch = batches.get("b1")

            batches._dao.claim(
                Q(status="ready"),
                {"status": "claimed", "tags": iter(["a", "b"])},
                limit=10,
                order_by=["seq"],
                hold_back=hold_back,
            )

            assert batch.tags == ["a", "b"]

        assert batches.get("b1").tags == ["a", "b"]

    def test_an_aggregate_the_claim_loads_first_has_its_event_position(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one", "two")
        batch = batches.get("b1")
        batch.raise_(BatchOpened(batch_id="b1"))
        batches.add(batch)
        with UnitOfWork():
            position = batches.get("b1")._event_position

        with UnitOfWork():
            (claimed,) = self._claim(batches, hold_back)

            assert claimed._event_position == position == 0

    def test_a_refused_claim_drops_the_event_its_invariant_raised(
        self, test_domain, hold_back
    ):
        batches = self._batches(test_domain, "one")

        with UnitOfWork():
            batch = batches.get("b1")
            batch.key = "announced"
            batch.raise_(BatchOpened(batch_id="before"))
            batches.add(batch)
            position = batch._event_position

            with pytest.raises(ValidationError):
                self._claim(batches, hold_back)

            assert [event.batch_id for event in batch._events] == ["before"]
            assert batch._event_position == position

    @pytest.mark.parametrize(
        "steps",
        [
            ["claim"],
            ["load", "claim"],
            ["load", "save", "claim"],
            ["load", "claim", "save"],
            ["load", "save", "claim", "save"],
            ["claim", "save"],
        ],
        ids="-".join,
    )
    def test_a_rollback_puts_back_the_version_from_before_the_claim(
        self, test_domain, hold_back, steps
    ):
        batches = self._batches(test_domain, "one", "two")
        version = batches.get("b1")._version

        uow = UnitOfWork()
        uow.start()
        try:
            for step in steps:
                if step == "load":
                    batch = batches.get("b1")
                elif step == "claim":
                    (batch,) = self._claim(batches, hold_back)
                else:
                    batch.seq += 1
                    batches.add(batch)
        finally:
            uow.rollback()

        assert batches.get("b1")._version == version
        assert (batch._version, batch._next_version) == (version, version + 1)

        batch.seq = 9
        batches.add(batch)

        stored = batches.get("b1")
        assert (stored.seq, stored._version) == (9, version + 1)

    def test_a_rollback_of_a_new_claimed_aggregate_lets_it_be_added_again(
        self, test_domain, hold_back
    ):
        batches = test_domain.repository_for(KeyedBatch)
        parts = [BatchPart(name="one"), BatchPart(name="two")]
        batch = KeyedBatch(id="b1", key="k1", seq=0, parts=parts)

        uow = UnitOfWork()
        uow.start()
        try:
            batches.add(batch)
            self._claim(batches, hold_back)
        finally:
            uow.rollback()

        assert (batch._version, batch._next_version) == (-1, 0)
        batches.add(batch)
        assert batches.get("b1")._version == 0


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestClaimAdvancesVersion:
    def test_the_stored_row_and_the_returned_entity_carry_the_next_version(
        self, test_domain
    ):
        repo = test_domain.repository_for(ClaimJob)
        job = _saved_twice(test_domain)
        version = repo.get(job.id)._version

        claimed = repo._dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10)

        assert [c.id for c in claimed] == [job.id]
        assert claimed[0]._version == version + 1
        assert repo.get(job.id)._version == version + 1

        claimed[0].locked_by = "w1"
        with UnitOfWork():
            repo.add(claimed[0])

        stored = repo.get(job.id)
        assert stored._version == version + 2
        assert stored.locked_by == "w1"

    def test_a_held_back_claim_advances_the_version(self, test_domain):
        _keyed(test_domain, _row("a", 0, "k1"), _row("b", 1, "k1"))
        repo = test_domain.repository_for(KeyedJob)
        versions = {label: repo.get(label)._version for label in ("a", "b")}

        claimed = repo._dao.claim(
            Q(status="ready"),
            {"status": "claimed"},
            limit=10,
            order_by=["seq"],
            hold_back=HOLD_BY_KEY,
        )

        assert [job.id for job in claimed] == ["a", "b"]
        for job in claimed:
            assert job._version == versions[job.id] + 1
            assert repo.get(job.id)._version == versions[job.id] + 1

        claimed[1].priority = 7
        with UnitOfWork():
            repo.add(claimed[1])

        assert repo.get("b")._version == versions["b"] + 2

    def test_a_candidate_written_since_it_was_read_is_not_claimed(
        self, test_domain, monkeypatch
    ):
        _skip_if_native_claim(test_domain)
        repo = test_domain.repository_for(ClaimJob)
        job = _saved_twice(test_domain)
        dao = repo._dao
        update_all = dao._update_all_unlocked

        def another_writer_saves_the_row_first(criteria, values):
            stored = repo.get(job.id)
            stored.priority += 1
            repo.add(stored)
            return update_all(criteria, values)

        monkeypatch.setattr(
            dao, "_update_all_unlocked", another_writer_saves_the_row_first
        )

        claimed = dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10)

        assert claimed == []
        assert repo.get(job.id).status == "ready"


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
def test_a_projection_is_claimed_inside_a_unit_of_work(test_domain):
    repo = test_domain.repository_for(ClaimJobView)
    repo.add(ClaimJobView(job_id="j1"))

    with UnitOfWork():
        claimed = repo._dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10)

    assert [(view.job_id, view.status) for view in claimed] == [("j1", "claimed")]
    assert repo.get("j1").status == "claimed"


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
def test_a_refused_projection_claim_caught_in_a_unit_of_work_commits_nothing(
    test_domain,
):
    repo = test_domain.repository_for(ClaimJobView)
    repo.add(ClaimJobView(job_id="j1"))

    with UnitOfWork():
        with pytest.raises(ValidationError):
            repo._dao.claim(
                Q(status="ready"), {"status": "claimed", "attempts": -1}, limit=10
            )

    stored = repo.get("j1")
    assert (stored.status, stored.attempts) == ("ready", 0)


@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
def test_a_class_with_no_version_is_claimed_as_before(test_domain):
    repo = test_domain.repository_for(ClaimJobView)
    repo.add(ClaimJobView(job_id="j1"))

    claimed = repo._dao.claim(Q(status="ready"), {"status": "claimed"}, limit=10)

    assert [view.job_id for view in claimed] == ["j1"]
    assert claimed[0].status == "claimed"
    assert not hasattr(claimed[0], "_version")
    assert repo.get("j1").status == "claimed"


@dataclasses.dataclass
class _KeyOrderRun:
    """The state the workers of one key-order contention run share."""

    start: threading.Barrier
    done: set[str] = dataclasses.field(default_factory=set)
    out_of_order: list[str] = dataclasses.field(default_factory=list)
    lock: threading.Lock = dataclasses.field(default_factory=threading.Lock)
    errors: list[Exception] = dataclasses.field(default_factory=list)


def _claim_in_key_order(test_domain, run: _KeyOrderRun) -> None:
    """Claim keyed rows two at a time, check their order, and finish them.

    Stops after 50 claims in a row that find nothing.
    """
    ctx = test_domain.domain_context()
    ctx.push()
    try:
        repo = test_domain.repository_for(KeyedJob)
        dao = repo._dao
        run.start.wait()
        idle = 0
        while idle < 50:
            claimed = dao.claim(
                Q(status="ready"),
                {"status": "claimed"},
                limit=2,
                order_by=["seq"],
                hold_back=HOLD_BY_KEY,
            )
            if not claimed:
                idle += 1
                time.sleep(0.005)
                continue
            idle = 0
            _record_out_of_order(claimed, run)
            # Hold the claim open so the other worker tries to claim while these
            # rows are still unfinished.
            time.sleep(0.02)
            _finish(repo, claimed, run)
    except Exception as exc:
        run.errors.append(exc)
    finally:
        ctx.pop()


def _record_out_of_order(claimed: list, run: _KeyOrderRun) -> None:
    """Record each claimed row that comes out of key order.

    A row is out of order when an earlier row of its key is neither finished nor
    claimed in the same batch.
    """
    claimed_ids = {job.id for job in claimed}
    with run.lock:
        for job in claimed:
            key, n = job.id.rsplit("-", 1)
            earlier = {f"{key}-{m}" for m in range(int(n))}
            if earlier - run.done - claimed_ids:
                run.out_of_order.append(job.id)


def _finish(repo, claimed: list, run: _KeyOrderRun) -> None:
    for job in claimed:
        # Recorded before the commit, so a claim that already
        # sees the row finished never finds it missing here.
        with run.lock:
            run.done.add(job.id)
        fresh = repo.get(job.id)
        fresh.status = "done"
        repo.add(fresh)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.TRANSACTIONS,
    DatabaseCapabilities.NATIVE_CLAIM,
)
class TestClaimHoldBackUnderContention:
    """Run on a NATIVE_CLAIM provider, whose single claim statement keeps order.

    Two workers on separate connections never take a key's rows out of order.
    The portable claim on other providers reads and updates in separate
    statements, so it makes no such promise under contention.
    """

    def test_a_row_another_connection_is_claiming_holds_the_later_row(
        self, test_domain
    ):
        _keyed(test_domain, _row("a", 0, "k1"), _row("b", 1, "k1"))
        dao = test_domain.repository_for(KeyedJob)._dao

        # Worker 1 locks "a" in an open transaction on its own connection.
        # NATIVE_CLAIM promises no engine, so only a SQLAlchemy adapter can
        # take the lock here.
        engine = getattr(dao.provider._adapter, "_engine", None)
        if engine is None:
            pytest.skip("locking a row needs a SQLAlchemy engine")
        with engine.connect() as conn:
            with conn.begin():
                table = dao.database_model_cls.__table__
                conn.execute(
                    table.select().where(table.c.id == "a").with_for_update()
                ).all()

                # Worker 2 skips the locked "a" and must not take "b".
                result: list[list[str]] = []

                def worker() -> None:
                    ctx = test_domain.domain_context()
                    ctx.push()
                    try:
                        result.append(_claim_keyed(test_domain))
                    finally:
                        ctx.pop()

                thread = threading.Thread(target=worker)
                thread.start()
                thread.join(timeout=20)
                assert not thread.is_alive()

        assert result == [[]]

    def test_no_row_is_claimed_before_its_earlier_rows_finish(self, test_domain):
        keys = ("k1", "k2", "k3")
        per_key = 8
        _keyed(
            test_domain,
            *[
                _row(f"{key}-{n}", n * len(keys) + i, key)
                for n in range(per_key)
                for i, key in enumerate(keys)
            ],
        )

        n_workers = 2
        run = _KeyOrderRun(start=threading.Barrier(n_workers, timeout=15))

        _run_in_threads(
            lambda idx: _claim_in_key_order(test_domain, run),
            n_workers,
            join_timeout=30,
        )

        assert not run.errors, f"worker(s) raised during claim: {run.errors}"
        assert len(run.done) == len(keys) * per_key
        assert run.out_of_order == []
