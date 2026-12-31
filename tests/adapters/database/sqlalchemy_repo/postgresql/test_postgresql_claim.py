"""``SADAO.claim`` claims rows in one ``FOR UPDATE SKIP LOCKED`` statement.

``DAO.claim`` runs it because the PostgreSQL provider declares ``NATIVE_CLAIM``.
The generic claim tests cover the claim contract.
"""

import datetime
import threading

import pytest
from sqlalchemy import event

from protean import Aggregate, DatabaseModel, Event, invariant
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError, ValidationError
from protean.fields import field
from protean.infra import dao_tracking
from protean.integrations.pytest import assert_query_count
from protean.port.dao import HoldBack
from protean.utils import occ_trace
from protean.utils.globals import current_domain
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


LOADED_BY_INVARIANT: list["GuardedClaimJob"] = []


class JobClaimed(Event, part_of="GuardedClaimJob"):
    job_id: str


class GuardedClaimJob(Aggregate):
    id: str = field(identifier=True, max_length=20)
    status: str = field(max_length=20, default="ready")
    key: str | None = field(max_length=20, default=None)
    seq: int
    note: str | None = field(max_length=20, default=None)
    # The job that the invariant below loads from the repository.
    loads: str | None = field(max_length=20, default=None)

    @invariant.post
    def a_claimed_job_loads_another_job_claimed(self):
        if self.status == "claimed" and self.loads:
            loaded = current_domain.repository_for(GuardedClaimJob).get(self.loads)
            LOADED_BY_INVARIANT.append(loaded)

    @invariant.post
    def a_claimed_job_with_the_announced_note_raises_an_event(self):
        if self.status == "claimed" and self.note == "announced":
            self.raise_(JobClaimed(job_id=self.id))

    @invariant.post
    def a_claimed_job_with_the_audited_note_saves_an_audit(self):
        if self.status == "claimed" and self.note == "audited":
            audits = current_domain.repository_for(JobAudit)
            audit = audits.get(self.id)
            audit.claims += 1
            audit.raise_(ClaimAudited(job_id=self.id))
            audits.add(audit)

    @invariant.post
    def a_claimed_job_with_the_counted_note_saves_the_ledger(self):
        if self.status == "claimed" and self.note == "counted":
            ledgers = current_domain.repository_for(ClaimLedger)
            ledger = ledgers.get("L")
            ledger.claims += 1
            ledgers.add(ledger)

    @invariant.post
    def a_claimed_job_is_not_blocked(self):
        if self.status == "claimed" and self.note == "blocked":
            raise ValidationError({"note": ["is blocked"]})


class ClaimAudited(Event, part_of="JobAudit"):
    job_id: str


class JobAudit(Aggregate, database="secondary"):
    id: str = field(identifier=True, max_length=20)
    claims: int = 0


class ClaimLedger(Aggregate):
    id: str = field(identifier=True, max_length=20)
    claims: int = 0


class ClaimLedgerModel(
    DatabaseModel, part_of=ClaimLedger, schema_name="pg_claim_ledger"
):
    pass


class GuardedClaimJobModel(
    DatabaseModel,
    part_of=GuardedClaimJob,
    schema_name="pg_invariant_claim_job",
):
    pass


HOLD_BY_KEY = HoldBack(
    group_by=("key",),
    applies=Q(key__isnull=False),
    holds=Q(status__in=["ready", "claimed", "failed"]),
    order=("seq",),
    lane_of=lambda row: None if row.key is None else 0,
)

plain_and_held_back = pytest.mark.parametrize(
    "hold_back", [None, HOLD_BY_KEY], ids=["plain", "held-back"]
)


@pytest.fixture
def jobs(test_domain):
    test_domain.register(GuardedClaimJob)
    test_domain.register(GuardedClaimJobModel)
    test_domain.register(JobClaimed)
    test_domain.config["databases"]["secondary"] = {"provider": "memory"}
    test_domain.register(JobAudit)
    test_domain.register(ClaimAudited)
    test_domain.register(ClaimLedger)
    test_domain.register(ClaimLedgerModel)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(GuardedClaimJob)
    dao = repo._dao
    ledger_dao = test_domain.repository_for(ClaimLedger)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    dao.delete_all()
    ledger_dao.delete_all()
    LOADED_BY_INVARIANT.clear()
    return repo


def _claim_jobs(jobs, hold_back=None, limit=10):
    return jobs._dao.claim(
        Q(status="ready"),
        {"status": "claimed"},
        limit=limit,
        order_by=["seq"],
        hold_back=hold_back,
    )


def _another_transaction_writes(jobs, job_id, **values):
    """Commit ``values`` and the next version to the row of ``job_id``."""
    dao = jobs._dao.outside_uow()
    version = dao.get(job_id)._version
    updated = dao.update_all(Q(id=job_id), {**values, "_version": version + 1})
    assert updated == 1


def _stored(jobs, job_id):
    row = jobs._dao.outside_uow().get(job_id)
    return row.status, row.note, row._version


@pytest.mark.postgresql
class TestPostgresClaimInsideAUnitOfWork:
    @plain_and_held_back
    def test_a_held_row_another_transaction_moved_on_is_not_claimed(
        self, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))

        with UnitOfWork():
            job = jobs.get("a")
            version = job._version
            _another_transaction_writes(jobs, "a", note="theirs")

            assert _claim_jobs(jobs, hold_back) == []
            assert (job.status, job.note, job._version) == ("ready", None, version)

        assert _stored(jobs, "a") == ("ready", "theirs", version + 1)

    @plain_and_held_back
    def test_a_stale_held_row_leaves_its_place_in_the_limit(self, jobs, hold_back):
        jobs.add(GuardedClaimJob(id="a", seq=0, key="k1"))
        jobs.add(GuardedClaimJob(id="b", seq=1, key="k2"))
        jobs.add(GuardedClaimJob(id="c", seq=2, key="k3"))

        with UnitOfWork():
            jobs.get("a")
            current = jobs.get("b")
            _another_transaction_writes(jobs, "a", note="theirs")

            (claimed,) = _claim_jobs(jobs, hold_back, limit=1)

            assert claimed is current

        assert [_stored(jobs, job_id)[0] for job_id in "abc"] == [
            "ready",
            "claimed",
            "ready",
        ]

    def test_a_stale_held_row_holds_back_the_later_row_of_its_key(self, jobs):
        jobs.add(GuardedClaimJob(id="a", seq=0, key="k1"))
        jobs.add(GuardedClaimJob(id="b", seq=1, key="k1"))
        jobs.add(GuardedClaimJob(id="c", seq=2, key="k2"))

        with UnitOfWork():
            jobs.get("a")
            _another_transaction_writes(jobs, "a", note="theirs")

            claimed = _claim_jobs(jobs, HOLD_BY_KEY)

        assert [job.id for job in claimed] == ["c"]
        assert _stored(jobs, "b")[0] == "ready"

    @plain_and_held_back
    def test_a_refusal_on_a_later_row_undoes_the_held_row_before_it(
        self, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        jobs.add(GuardedClaimJob(id="b", seq=1))

        with UnitOfWork():
            first = jobs.get("a")
            second = jobs.get("b")
            versions = (first._version, first._next_version)
            second.note = "blocked"

            with pytest.raises(ValidationError) as err:
                _claim_jobs(jobs, hold_back)

            assert err.value.messages == {"note": ["is blocked"]}
            assert first.status == "ready"
            assert (first._version, first._next_version) == versions
            assert not first.state_.is_changed
            assert (second.status, second.note) == ("ready", "blocked")

        assert _stored(jobs, "a") == ("ready", None, versions[0])
        assert _stored(jobs, "b") == ("ready", None, versions[0])

    @plain_and_held_back
    def test_a_refusal_on_a_later_row_drops_the_event_of_the_saved_row_before_it(
        self, test_domain, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))

        with UnitOfWork():
            first = jobs.get("a")
            first.note = "announced"
            jobs.add(first)
            position = first._event_position

            with pytest.raises(ValidationError):
                _claim_jobs(jobs, hold_back)

            assert first._events == []
            assert first._event_position == position

        stream = f"{GuardedClaimJob.meta_.stream_category}-a"
        assert test_domain.event_store.read(stream) == []

    @plain_and_held_back
    def test_a_refusal_on_a_later_row_leaves_an_unheld_row_untracked(
        self, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))
        version = _stored(jobs, "a")[2]

        with UnitOfWork():
            with pytest.raises(ValidationError) as err:
                _claim_jobs(jobs, hold_back)

            assert err.value.messages == {"note": ["is blocked"]}
            loaded = jobs.get("a")
            assert (loaded.status, loaded._version) == ("ready", version)

        assert _stored(jobs, "a") == ("ready", None, version)
        assert _stored(jobs, "b") == ("ready", "blocked", version)

    @plain_and_held_back
    def test_an_unheld_row_at_another_version_than_the_held_ones_is_claimed(
        self, jobs, hold_back
    ):
        for seq, job_id in enumerate("abc"):
            jobs.add(GuardedClaimJob(id=job_id, seq=seq))
        _another_transaction_writes(jobs, "b", note="one save")
        _another_transaction_writes(jobs, "c", note="one save")
        _another_transaction_writes(jobs, "c", note="two saves")

        with UnitOfWork():
            held = [jobs.get("a"), jobs.get("b")]
            assert held[0]._version != held[1]._version

            claimed = _claim_jobs(jobs, hold_back)

            assert [job.id for job in claimed] == ["a", "b", "c"]
            assert claimed[0] is held[0]
            assert claimed[1] is held[1]

    @plain_and_held_back
    def test_an_invariant_that_loads_a_claimed_job_gets_the_claimed_instance(
        self, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        jobs.add(GuardedClaimJob(id="b", seq=1, loads="a"))

        with UnitOfWork():
            first, _ = _claim_jobs(jobs, hold_back)

            (loaded,) = LOADED_BY_INVARIANT
            assert loaded is first
            assert jobs.get("a") is first

    @plain_and_held_back
    def test_a_refusal_drops_a_job_that_an_invariant_loaded(self, jobs, hold_back):
        jobs.add(GuardedClaimJob(id="a", seq=0, loads="b"))
        jobs.add(GuardedClaimJob(id="b", seq=1))
        jobs.add(GuardedClaimJob(id="c", seq=2, note="blocked"))
        jobs.add(GuardedClaimJob(id="d", seq=3, status="done"))
        version = _stored(jobs, "b")[2]

        with UnitOfWork():
            held = jobs.get("d")
            with pytest.raises(ValidationError):
                _claim_jobs(jobs, hold_back)

            assert [job.id for job in LOADED_BY_INVARIANT] == ["b"]
            assert jobs.get("d") is held
            loaded = jobs.get("b")
            assert (loaded.status, loaded._version) == ("ready", version)
            loaded.note = "mine"
            jobs.add(loaded)

        assert _stored(jobs, "b") == ("ready", "mine", version + 1)

    @plain_and_held_back
    def test_a_refusal_keeps_a_save_that_an_invariant_made_on_another_provider(
        self, test_domain, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0, note="audited"))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))
        audits = test_domain.repository_for(JobAudit)
        audits.add(JobAudit(id="a"))

        with UnitOfWork():
            with pytest.raises(ValidationError) as err:
                _claim_jobs(jobs, hold_back)

            assert err.value.messages == {"note": ["is blocked"]}

        assert _stored(jobs, "a")[0] == "ready"
        assert audits.get("a").claims == 1
        stream = f"{JobAudit.meta_.stream_category}-a"
        (message,) = test_domain.event_store.read(stream)
        assert message.data["job_id"] == "a"

    @plain_and_held_back
    @pytest.mark.parametrize("saved_before", [False, True], ids=["loaded", "saved"])
    def test_a_rollback_after_a_refusal_lets_an_aggregate_an_invariant_saved_be_saved(
        self, test_domain, jobs, hold_back, saved_before
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0, note="counted"))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))
        ledgers = test_domain.repository_for(ClaimLedger)
        ledgers.add(ClaimLedger(id="L"))

        uow = UnitOfWork()
        uow.start()
        try:
            ledger = ledgers.get("L")
            if saved_before:
                ledger.claims = 5
                ledgers.add(ledger)
            with pytest.raises(ValidationError) as err:
                _claim_jobs(jobs, hold_back)
        finally:
            uow.rollback()

        assert err.value.messages == {"note": ["is blocked"]}
        stored = ledgers.get("L")
        assert (stored.claims, stored._version) == (0, 0)
        assert (ledger._version, ledger._next_version) == (0, 1)

        ledger.claims = 9
        ledgers.add(ledger)

        stored = ledgers.get("L")
        assert (stored.claims, stored._version) == (9, 1)

    @plain_and_held_back
    def test_a_save_after_a_refusal_and_before_the_rollback_is_refused(
        self, test_domain, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0, note="counted"))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))
        ledgers = test_domain.repository_for(ClaimLedger)
        ledgers.add(ClaimLedger(id="L"))

        uow = UnitOfWork()
        uow.start()
        try:
            ledger = ledgers.get("L")
            with pytest.raises(ValidationError):
                _claim_jobs(jobs, hold_back)
            ledger.claims = 7
            with pytest.raises(ExpectedVersionError):
                ledgers.add(ledger)
        finally:
            uow.rollback()

        ledger.claims = 9
        ledgers.add(ledger)

        stored = ledgers.get("L")
        assert (stored.claims, stored._version) == (9, 1)

    @plain_and_held_back
    def test_the_claim_is_one_update_in_one_savepoint(
        self, test_domain, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        jobs.add(GuardedClaimJob(id="b", seq=1))
        engine = provider_adapter(test_domain, "default")._engine
        savepoints = []

        def record_savepoint(conn, name):
            savepoints.append(name)

        with UnitOfWork():
            jobs.get("a")
            event.listen(engine, "savepoint", record_savepoint)
            try:
                with assert_query_count(1, engine) as statements:
                    claimed = _claim_jobs(jobs, hold_back)
            finally:
                event.remove(engine, "savepoint", record_savepoint)

        assert [job.id for job in claimed] == ["a", "b"]
        (statement,) = [text for text in statements if "RETURNING" in text]
        assert "UPDATE" in statement
        assert len(savepoints) == 1

    @plain_and_held_back
    def test_a_claim_outside_a_unit_of_work_tracks_nothing_in_one_statement(
        self, test_domain, jobs, hold_back, monkeypatch
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        engine = provider_adapter(test_domain, "default")._engine

        def fail(*args):
            raise AssertionError("a claim outside a Unit of Work must not track")

        monkeypatch.setattr(dao_tracking, "track", fail)
        monkeypatch.setattr(dao_tracking, "sync_event_position", fail)
        statements = []

        def record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            (claimed,) = _claim_jobs(jobs, hold_back)
        finally:
            event.remove(engine, "before_cursor_execute", record)

        assert claimed.status == "claimed"
        assert len(statements) == 1
        assert "RETURNING" in statements[0]

    def test_a_standalone_dao_claims_a_new_instance_in_a_unit_of_work(self, jobs):
        jobs.add(GuardedClaimJob(id="a", seq=0))

        with UnitOfWork():
            held = jobs.get("a")

            (claimed,) = jobs._dao.outside_uow().claim(
                Q(status="ready"), {"status": "claimed"}, limit=1
            )

            assert claimed is not held
            assert held.status == "ready"
            assert _stored(jobs, "a")[0] == "claimed"

    def test_an_aggregate_added_claimed_and_saved_in_one_unit_of_work_commits(
        self, jobs
    ):
        # While ``occ_trace`` is active, the session keeps each model it inserts,
        # so the second save finds the model from before the claim's UPDATE.
        with occ_trace.capture(), UnitOfWork():
            job = GuardedClaimJob(id="a", seq=0)
            jobs.add(job)
            (claimed,) = _claim_jobs(jobs)
            assert claimed is job
            job.note = "mine"
            jobs.add(job)

        status, note, version = _stored(jobs, "a")
        assert (status, note) == ("claimed", "mine")
        assert version == job._version
