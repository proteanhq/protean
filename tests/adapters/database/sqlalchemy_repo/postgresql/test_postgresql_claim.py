"""``SADAO.claim`` claims rows in one ``FOR UPDATE SKIP LOCKED`` statement.

``DAO.claim`` runs it because the PostgreSQL provider declares ``NATIVE_CLAIM``.
The generic claim tests cover the claim contract.
"""

import datetime
import threading
from contextlib import contextmanager

import pytest
from sqlalchemy import event

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    Event,
    Projection,
    ValueObject,
    apply,
    invariant,
)
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import IncorrectUsageError, ValidationError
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
    def a_claimed_job_runs_the_action_of_its_note(self):
        if self.status == "claimed" and self.note in CLAIM_ACTIONS:
            CLAIM_ACTIONS[self.note]()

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


class Noted(Event, part_of="NotedLedger"):
    by: str


class EntryMark(Entity, part_of="LedgerEntry"):
    id: str = field(identifier=True, max_length=20)


class EntryMarkModel(
    DatabaseModel, part_of=EntryMark, schema_name="pg_ledger_entry_mark"
):
    pass


class LedgerEntry(Entity, part_of="NotedLedger"):
    id: str = field(identifier=True, max_length=20)
    text: str = field(max_length=20, default="first")
    marks: list[EntryMark] = field(default_factory=list)


class LedgerEntryModel(
    DatabaseModel, part_of=LedgerEntry, schema_name="pg_ledger_entry"
):
    pass


class LedgerSeal(Entity, part_of="NotedLedger"):
    id: str = field(identifier=True, max_length=20)


class LedgerSealModel(DatabaseModel, part_of=LedgerSeal, schema_name="pg_ledger_seal"):
    pass


class NotedLedger(Aggregate):
    id: str = field(identifier=True, max_length=20)
    name: str = field(max_length=20, default="first")
    claims: int = 0
    entries: list[LedgerEntry] = field(default_factory=list)
    seal: LedgerSeal | None = None


class NotedLedgerModel(
    DatabaseModel, part_of=NotedLedger, schema_name="pg_noted_ledger"
):
    pass


class FactLedger(Aggregate, fact_events=True):
    id: str = field(identifier=True, max_length=20)
    claims: int = 0


class FactLedgerModel(DatabaseModel, part_of=FactLedger, schema_name="pg_fact_ledger"):
    pass


class ClaimCounted(Event, part_of="EventedLedger"):
    ledger_id: str
    by: str


class EventedLedger(Aggregate, event_sourced=True):
    id: str = field(identifier=True, max_length=20)
    claims: int = 0

    @apply
    def count(self, event: ClaimCounted) -> None:
        self.id = event.ledger_id
        self.claims += 1


class RowStatus(ValueObject):
    name: str = field(max_length=20)
    note: str | None = field(max_length=20, default=None)

    @invariant.post
    def a_claimed_row_runs_the_action_of_its_note(self):
        if self.name == "claimed" and self.note in CLAIM_ACTIONS:
            CLAIM_ACTIONS[self.note]()

    @invariant.post
    def a_claimed_row_is_not_blocked(self):
        if self.name == "claimed" and self.note == "blocked":
            raise ValidationError({"note": ["is blocked"]})


class ClaimRow(Projection):
    id: str = field(identifier=True, max_length=20)
    seq: int
    status: RowStatus


class ClaimRowModel(DatabaseModel, part_of=ClaimRow, schema_name="pg_claim_row"):
    pass


def _note_ledger(*entries, clear=False):
    ledgers = current_domain.repository_for(NotedLedger)
    ledger = ledgers.get("L")
    ledger.claims += 1
    if clear:
        ledger.entries.clear()
    for entry_id in entries:
        ledger.entries.append(LedgerEntry(id=entry_id))
    ledger.raise_(Noted(by="claim"))
    ledgers.add(ledger)


def _edit_the_entry():
    ledgers = current_domain.repository_for(NotedLedger)
    ledger = ledgers.get("L")
    ledger.entries[0].text = "claim"
    ledgers.add(ledger)


def _note_ledger_then_interrupt():
    _note_ledger()
    raise KeyboardInterrupt


def _change_ledger_without_a_save():
    current_domain.repository_for(NotedLedger).get("L").claims += 1


def _count_on_the_fact_ledger():
    ledgers = current_domain.repository_for(FactLedger)
    ledger = ledgers.get("L")
    ledger.claims += 1
    ledgers.add(ledger)


def _count_on_the_evented_ledger():
    ledgers = current_domain.repository_for(EventedLedger)
    ledger = ledgers.get("L")
    ledger.raise_(ClaimCounted(ledger_id="L", by="claim"))
    ledgers.add(ledger)


def _save_job_a():
    jobs = current_domain.repository_for(GuardedClaimJob)
    job = jobs.get("a")
    job.key = "saved"
    jobs.add(job)


def _claim_the_ledger():
    dao = current_domain.repository_for(NotedLedger)._dao
    (ledger,) = dao.claim(Q(name="first"), {"name": "claimed"}, limit=1)
    assert ledger.name == "claimed"


def _catch_a_refused_claim():
    """Claim the jobs in status ``inner``, one of which refuses."""
    dao = current_domain.repository_for(GuardedClaimJob)._dao
    with pytest.raises(ValidationError):
        dao.claim(Q(status="inner"), {"status": "claimed"}, limit=5, order_by="seq")


def _catch_a_refused_claim_then_change_the_ledger():
    _catch_a_refused_claim()
    _change_ledger_without_a_save()


def _note_ledger_then_catch_a_refused_claim():
    _note_ledger()
    _catch_a_refused_claim()


# What the invariant of a claimed job does for each of these notes.
CLAIM_ACTIONS = {
    "noted": _note_ledger,
    "noted-entry": lambda: _note_ledger("from-claim"),
    "noted-removal": lambda: _note_ledger(clear=True),
    "noted-edit": _edit_the_entry,
    "noted-interrupt": _note_ledger_then_interrupt,
    "unsaved": _change_ledger_without_a_save,
    "facts": _count_on_the_fact_ledger,
    "evented": _count_on_the_evented_ledger,
    "saves-a": _save_job_a,
    "claims-ledger": _claim_the_ledger,
    "inner-refusal": _catch_a_refused_claim_then_change_the_ledger,
    "noted-then-inner": _note_ledger_then_catch_a_refused_claim,
}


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
    for element in (
        NotedLedger,
        NotedLedgerModel,
        LedgerEntry,
        LedgerEntryModel,
        EntryMark,
        EntryMarkModel,
        LedgerSeal,
        LedgerSealModel,
        Noted,
        FactLedger,
        FactLedgerModel,
        EventedLedger,
        ClaimCounted,
        RowStatus,
        ClaimRow,
        ClaimRowModel,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(GuardedClaimJob)
    dao = repo._dao
    other_daos = [
        test_domain.repository_for(cls)._dao
        for cls in (
            ClaimLedger,
            EntryMark,
            LedgerEntry,
            LedgerSeal,
            NotedLedger,
            FactLedger,
            ClaimRow,
        )
    ]
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    dao.delete_all()
    for other_dao in other_daos:
        other_dao.delete_all()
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
    def test_an_aggregate_an_invariant_saved_can_be_saved_after_a_refusal(
        self, test_domain, jobs, hold_back
    ):
        jobs.add(GuardedClaimJob(id="a", seq=0, note="counted"))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))
        ledgers = test_domain.repository_for(ClaimLedger)
        ledgers.add(ClaimLedger(id="L"))

        with UnitOfWork():
            ledger = ledgers.get("L")
            with pytest.raises(ValidationError):
                _claim_jobs(jobs, hold_back)
            ledger.claims = 7
            ledgers.add(ledger)

        stored = ledgers.get("L")
        assert (stored.claims, stored._version) == (7, 1)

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


def _ledger_state(ledger):
    """Return the state of ``ledger`` itself that a refused claim restores."""
    return {
        "name": ledger.name,
        "claims": ledger.claims,
        "version": ledger._version,
        "next_version": ledger._next_version,
        "event_position": ledger._event_position,
        "events": list(ledger._events),
        "changed": ledger.state_.is_changed,
        "last_save": ledger.state_.last_save,
    }


def _stored_ledger():
    """Return the name, the claims, the version and the entry ids of the stored ledger."""
    ledger = current_domain.repository_for(NotedLedger)._dao.outside_uow().get("L")
    entries = current_domain.repository_for(LedgerEntry)._dao.outside_uow()
    ids = sorted(entry.id for entry in entries.query.all().items)
    return ledger.name, ledger.claims, ledger._version, ids


def _stored_ids(entity_cls):
    dao = current_domain.repository_for(entity_cls)._dao.outside_uow()
    return sorted(row.id for row in dao.query.all().items)


def _remove_the_entry(ledger):
    ledger.entries.remove(ledger.entries[0])


def _remove_the_mark(ledger):
    marks = ledger.entries[0].marks
    marks.remove(marks[0])


def _replace_the_entry(ledger):
    """Replace the entry with a new object for the same row, and return the new one."""
    _remove_the_entry(ledger)
    replacement = LedgerEntry(id="e1")
    ledger.entries.append(replacement)
    assert [mark.id for mark in replacement.marks] == ["m1"]
    return replacement


def _clear_the_seal(ledger):
    ledger.seal = None


def _replace_the_seal(ledger):
    ledger.seal = LedgerSeal(id="s2")


def _add_evented_ledger(ledgers):
    ledger = EventedLedger(id="L")
    ledger.raise_(ClaimCounted(ledger_id="L", by="setup"))
    ledgers.add(ledger)


def _stored_events(aggregate_cls):
    """Return the data of each event in the stream of the ledger ``L``."""
    stream = f"{aggregate_cls.meta_.stream_category}-L"
    return [message.data for message in current_domain.event_store.read(stream)]


@contextmanager
def _rolled_back_uow():
    uow = UnitOfWork()
    uow.start()
    try:
        yield
    finally:
        uow.rollback()


def _refuse_claim(jobs, hold_back=None):
    with pytest.raises(ValidationError) as err:
        _claim_jobs(jobs, hold_back)
    assert err.value.messages == {"note": ["is blocked"]}


@pytest.mark.postgresql
class TestARefusedClaimRestoresASavedAggregate:
    """Job ``a`` runs the action of its note, and then job ``b`` refuses the claim."""

    @pytest.fixture
    def ledgers(self, test_domain, jobs):
        ledgers = test_domain.repository_for(NotedLedger)
        ledgers.add(NotedLedger(id="L", entries=[LedgerEntry(id="e1")]))
        return ledgers

    @pytest.fixture
    def refused(self, jobs):
        def seed(note):
            jobs.add(GuardedClaimJob(id="a", seq=0, note=note))
            jobs.add(GuardedClaimJob(id="b", seq=1, note="blocked"))

        return seed

    @plain_and_held_back
    def test_a_ledger_not_saved_before_the_claim(
        self, jobs, ledgers, refused, hold_back
    ):
        refused("noted")

        with UnitOfWork():
            ledger = ledgers.get("L")
            before = _ledger_state(ledger)

            _refuse_claim(jobs, hold_back)

            assert _ledger_state(ledger) == before
            assert ledgers.get("L") is ledger

        assert _stored_ledger() == ("first", 0, 0, ["e1"])
        assert _stored_events(NotedLedger) == []

    @plain_and_held_back
    def test_an_unsaved_change_from_before_the_claim_stays(
        self, jobs, ledgers, refused, hold_back
    ):
        refused("noted")

        with UnitOfWork():
            ledger = ledgers.get("L")
            ledger.name = "mine"

            _refuse_claim(jobs, hold_back)

            assert ledger.name == "mine"
            assert ledger.state_.is_changed is True
            ledgers.add(ledger)

        assert _stored_ledger() == ("mine", 0, 1, ["e1"])
        assert _stored_events(NotedLedger) == []

    @plain_and_held_back
    def test_a_save_and_its_event_from_before_the_claim_commit(
        self, jobs, ledgers, refused, hold_back
    ):
        refused("noted")

        with UnitOfWork():
            ledger = ledgers.get("L")
            ledger.name = "mine"
            ledger.raise_(Noted(by="caller"))
            ledgers.add(ledger)
            before = _ledger_state(ledger)

            _refuse_claim(jobs, hold_back)

            assert _ledger_state(ledger) == before

        assert _stored_ledger() == ("mine", 0, 1, ["e1"])
        (data,) = _stored_events(NotedLedger)
        assert data["by"] == "caller"

    @plain_and_held_back
    def test_a_child_that_the_invariant_added_is_gone(
        self, jobs, ledgers, refused, hold_back
    ):
        refused("noted-entry")

        with UnitOfWork():
            ledger = ledgers.get("L")

            _refuse_claim(jobs, hold_back)

            assert [entry.id for entry in ledger.entries] == ["e1"]
            ledger.name = "mine"
            ledgers.add(ledger)

        assert _stored_ledger() == ("mine", 0, 1, ["e1"])

    @pytest.mark.parametrize("note", ["noted-entry", "noted-removal"])
    def test_a_rollback_then_a_save_of_a_ledger_not_saved_before(
        self, jobs, ledgers, refused, note
    ):
        refused(note)

        uow = UnitOfWork()
        uow.start()
        try:
            ledger = ledgers.get("L")
            _refuse_claim(jobs)
        finally:
            uow.rollback()
        assert not ledger.state_.is_changed
        ledger.name = "mine"
        ledgers.add(ledger)

        assert _stored_ledger() == ("mine", 0, 1, ["e1"])
        assert _stored_events(NotedLedger) == []

    @pytest.mark.parametrize("note", ["noted-entry", "noted-removal"])
    def test_a_rollback_then_a_save_of_a_ledger_saved_with_a_new_child(
        self, jobs, ledgers, refused, note
    ):
        refused(note)

        uow = UnitOfWork()
        uow.start()
        try:
            ledger = ledgers.get("L")
            ledger.entries.append(LedgerEntry(id="e2"))
            ledgers.add(ledger)
            _refuse_claim(jobs)
        finally:
            uow.rollback()
        assert _stored_ledger() == ("first", 0, 0, ["e1"])
        ledgers.add(ledger)

        assert _stored_ledger() == ("first", 0, 1, ["e1", "e2"])
        assert _stored_events(NotedLedger) == []

    @pytest.mark.parametrize(
        ("remove", "entries", "marks", "seals"),
        [
            (_remove_the_entry, [], [], ["s1"]),
            (_remove_the_mark, ["e1"], [], ["s1"]),
            (_clear_the_seal, ["e1"], ["m1"], []),
            (_replace_the_seal, ["e1"], ["m1"], ["s2"]),
        ],
        ids=["entry", "mark-of-an-entry", "cleared-seal", "replaced-seal"],
    )
    def test_a_child_removed_before_the_claim_loses_its_row_at_the_next_save(
        self, test_domain, jobs, refused, remove, entries, marks, seals
    ):
        refused("noted")
        ledgers = test_domain.repository_for(NotedLedger)
        entry = LedgerEntry(id="e1", marks=[EntryMark(id="m1")])
        ledgers.add(NotedLedger(id="L", entries=[entry], seal=LedgerSeal(id="s1")))

        with UnitOfWork():
            ledger = ledgers.get("L")
            remove(ledger)

            _refuse_claim(jobs)

            ledgers.add(ledger)

        assert _stored_ids(LedgerEntry) == entries
        assert _stored_ids(EntryMark) == marks
        assert _stored_ids(LedgerSeal) == seals
        assert _stored_events(NotedLedger) == []

    @pytest.mark.parametrize("saved", ["before", "by-the-invariant"])
    def test_a_rollback_gives_a_replaced_entry_its_marks_from_before_the_save(
        self, test_domain, jobs, refused, saved
    ):
        refused("noted")
        ledgers = test_domain.repository_for(NotedLedger)
        entry = LedgerEntry(id="e1", marks=[EntryMark(id="m1")])
        ledgers.add(NotedLedger(id="L", entries=[entry]))

        with _rolled_back_uow():
            ledger = ledgers.get("L")
            replacement = _replace_the_entry(ledger)
            if saved == "before":
                # The save deletes the marks of the entry it replaces.
                ledgers.add(ledger)
                assert list(replacement.marks) == []
            _refuse_claim(jobs)
            if saved == "by-the-invariant":
                assert [mark.id for mark in replacement.marks] == ["m1"]
                replacement.marks.remove(replacement.marks[0])

        # A rollback undoes a save, and it keeps what the caller changed and
        # never saved.
        expected = ["m1"] if saved == "before" else []
        assert [mark.id for mark in replacement.marks] == expected

    def test_a_rollback_gives_an_entry_of_an_unheld_ledger_its_marks(
        self, test_domain, jobs, refused, monkeypatch
    ):
        ledgers = test_domain.repository_for(NotedLedger)
        entry = LedgerEntry(id="e1", marks=[EntryMark(id="m1")])
        ledgers.add(NotedLedger(id="L", entries=[entry]))
        replaced = []

        def save_a_replaced_entry():
            ledger = ledgers.get("L")
            replaced.append(_replace_the_entry(ledger))
            ledgers.add(ledger)
            assert list(replaced[0].marks) == []

        monkeypatch.setitem(CLAIM_ACTIONS, "plain", save_a_replaced_entry)
        refused("plain")

        with _rolled_back_uow():
            _refuse_claim(jobs)

        assert [mark.id for mark in replaced[0].marks] == ["m1"]

    def test_an_edit_of_a_child_is_gone(self, jobs, ledgers, refused):
        refused("noted-edit")

        with _rolled_back_uow():
            ledger = ledgers.get("L")
            (entry,) = ledger.entries
            last_save = entry.state_.last_save

            _refuse_claim(jobs)

            assert (entry.text, entry.state_.is_changed) == ("first", False)
            assert entry.state_.last_save == last_save
        # The rollback has no record of the edit to put back.
        assert not entry.state_.is_changed

    def test_a_save_after_the_refusal_can_be_repeated_after_a_rollback(
        self, jobs, ledgers, refused
    ):
        refused("noted")

        with _rolled_back_uow():
            ledger = ledgers.get("L")
            _refuse_claim(jobs)
            ledger.name = "mine"
            ledgers.add(ledger)
        ledgers.add(ledger)

        assert _stored_ledger() == ("mine", 0, 1, ["e1"])
        assert _stored_events(NotedLedger) == []

    def test_a_rollback_keeps_the_version_of_a_later_save_outside_it(
        self, jobs, ledgers, refused
    ):
        refused("noted")

        with _rolled_back_uow():
            ledger = ledgers.get("L")
            _refuse_claim(jobs)
            ledger.name = "mine"
            ledgers._dao.outside_uow().save(ledger)
            last_save = ledger.state_.last_save
        assert (ledger._version, ledger.state_.last_save) == (1, last_save)
        ledger.name = "again"
        ledgers.add(ledger)

        assert _stored_ledger() == ("again", 0, 2, ["e1"])

    def test_an_interrupt_during_the_claim_restores_the_ledger(
        self, jobs, ledgers, refused
    ):
        refused("noted-interrupt")

        with UnitOfWork():
            ledger = ledgers.get("L")
            before = _ledger_state(ledger)

            with pytest.raises(KeyboardInterrupt):
                _claim_jobs(jobs)

            assert _ledger_state(ledger) == before

        assert _stored_ledger() == ("first", 0, 0, ["e1"])

    def test_a_held_aggregate_of_another_provider_keeps_the_save(
        self, test_domain, jobs, refused
    ):
        refused("audited")
        audits = test_domain.repository_for(JobAudit)
        audits.add(JobAudit(id="a"))

        with UnitOfWork():
            audit = audits.get("a")

            _refuse_claim(jobs)

            assert (audit.claims, len(audit._events)) == (1, 1)

        assert audits.get("a").claims == 1
        stream = f"{JobAudit.meta_.stream_category}-a"
        (message,) = test_domain.event_store.read(stream)
        assert message.data["job_id"] == "a"

    @pytest.mark.parametrize("note", ["evented", "plain"])
    @pytest.mark.parametrize("saved", ["before", "after"])
    def test_a_save_of_an_event_sourced_ledger_around_a_refusal_commits(
        self, test_domain, jobs, refused, note, saved
    ):
        refused(note)
        ledgers = test_domain.repository_for(EventedLedger)
        _add_evented_ledger(ledgers)

        with UnitOfWork():
            ledger = ledgers.get("L")
            if saved == "after":
                _refuse_claim(jobs)
            ledger.raise_(ClaimCounted(ledger_id="L", by="caller"))
            ledgers.add(ledger)
            if saved == "before":
                _refuse_claim(jobs)

        events = _stored_events(EventedLedger)
        assert [data["by"] for data in events] == ["setup", "caller"]

    def test_a_refusal_keeps_the_record_of_a_write_from_before_the_claim(
        self, test_domain, jobs, ledgers, refused
    ):
        refused("plain")
        evented = test_domain.repository_for(EventedLedger)
        _add_evented_ledger(evented)

        with pytest.raises(IncorrectUsageError, match="NotedLedger"):
            with UnitOfWork():
                ledger = ledgers.get("L")
                ledger.name = "mine"
                ledgers.add(ledger)
                _refuse_claim(jobs)
                counted = evented.get("L")
                counted.raise_(ClaimCounted(ledger_id="L", by="caller"))
                evented.add(counted)

        assert _stored_ledger() == ("first", 0, 0, ["e1"])
        assert [data["by"] for data in _stored_events(EventedLedger)] == ["setup"]

    @pytest.mark.parametrize("pending", [False, True], ids=["clean", "pending-event"])
    def test_an_event_sourced_ledger(self, test_domain, jobs, refused, pending):
        refused("evented")
        ledgers = test_domain.repository_for(EventedLedger)
        _add_evented_ledger(ledgers)

        with UnitOfWork():
            ledger = ledgers.get("L")
            if pending:
                ledger.raise_(ClaimCounted(ledger_id="L", by="caller"))
            before = (ledger.claims, ledger._version, list(ledger._events))

            _refuse_claim(jobs)

            assert (ledger.claims, ledger._version, ledger._events) == before

        # No one but the invariant saved the ledger, so the commit appends nothing.
        assert [data["by"] for data in _stored_events(EventedLedger)] == ["setup"]

    def test_a_fact_event_from_the_claim_is_gone(self, test_domain, jobs, refused):
        refused("facts")
        ledgers = test_domain.repository_for(FactLedger)
        ledgers.add(FactLedger(id="L"))

        with UnitOfWork():
            ledger = ledgers.get("L")

            _refuse_claim(jobs)

            assert ledger._events == []
            ledger.claims = 5
            ledgers.add(ledger)
            assert [event.claims for event in ledger._events] == [5]

    def test_a_rollback_drops_a_fact_event_from_before_the_claim(
        self, test_domain, jobs, refused
    ):
        refused("facts")
        ledgers = test_domain.repository_for(FactLedger)
        ledgers.add(FactLedger(id="L"))

        with _rolled_back_uow():
            ledger = ledgers.get("L")
            ledger.claims = 3
            ledgers.add(ledger)

            _refuse_claim(jobs)

            assert [event.claims for event in ledger._events] == [3]
        assert ledger._events == []

    def test_a_rollback_drops_the_fact_event_of_an_unheld_ledger(
        self, test_domain, jobs, refused, monkeypatch
    ):
        ledgers = test_domain.repository_for(FactLedger)
        ledgers.add(FactLedger(id="L"))
        loaded = []

        def count_on_a_ledger_the_caller_does_not_hold():
            ledger = ledgers.get("L")
            loaded.append(ledger)
            ledger.claims += 1
            ledgers.add(ledger)
            assert [event.claims for event in ledger._events] == [1]

        monkeypatch.setitem(
            CLAIM_ACTIONS, "facts", count_on_a_ledger_the_caller_does_not_hold
        )
        refused("facts")

        with _rolled_back_uow():
            _refuse_claim(jobs)

        assert loaded[0]._events == []

    def test_a_fact_event_due_from_before_the_claim_stays_due(
        self, test_domain, jobs, refused
    ):
        refused("facts")
        ledgers = test_domain.repository_for(FactLedger)
        ledgers.add(FactLedger(id="L"))

        with UnitOfWork():
            ledger = ledgers.get("L")
            # An earlier save that wrote the row and then failed leaves this mark.
            ledger.state_.fact_event_due = True

            _refuse_claim(jobs)

            ledgers.add(ledger)
            assert [event.claims for event in ledger._events] == [0]

    def test_a_claimed_job_that_an_invariant_saved(self, jobs):
        jobs.add(GuardedClaimJob(id="a", seq=0))
        jobs.add(GuardedClaimJob(id="b", seq=1, note="saves-a"))
        jobs.add(GuardedClaimJob(id="c", seq=2, note="blocked"))

        uow = UnitOfWork()
        uow.start()
        try:
            job = jobs.get("a")
            _refuse_claim(jobs)
            assert (job.status, job.key) == ("ready", None)
            assert (job._version, job._next_version) == (0, 1)
            assert not job.state_.is_changed
        finally:
            uow.rollback()
        job.note = "mine"
        jobs.add(job)

        assert _stored(jobs, "a") == ("ready", "mine", 1)

    def test_a_ledger_that_a_nested_claim_took(self, jobs, ledgers, refused):
        refused("claims-ledger")

        with UnitOfWork():
            ledger = ledgers.get("L")
            before = _ledger_state(ledger)

            _refuse_claim(jobs)

            assert _ledger_state(ledger) == before

        assert _stored_ledger() == ("first", 0, 0, ["e1"])

    def test_a_save_undone_by_a_nested_refusal_is_no_write_of_the_outer_claim(
        self, jobs, ledgers, refused
    ):
        refused("inner-refusal")
        jobs.add(GuardedClaimJob(id="c", seq=2, status="inner", note="noted"))
        jobs.add(GuardedClaimJob(id="d", seq=3, status="inner", note="blocked"))

        with UnitOfWork():
            ledger = ledgers.get("L")

            _refuse_claim(jobs)

            # The nested refusal took back the save. The change made after it was
            # never saved, so it stays.
            assert ledger.claims == 1
            assert (ledger._version, ledger._next_version) == (0, 1)
            assert ledger._events == []

    def test_a_save_before_a_nested_refusal_is_a_write_of_the_outer_claim(
        self, jobs, ledgers, refused
    ):
        refused("noted-then-inner")
        jobs.add(GuardedClaimJob(id="c", seq=2, status="inner", note="blocked"))

        with UnitOfWork():
            ledger = ledgers.get("L")
            before = _ledger_state(ledger)

            _refuse_claim(jobs)

            assert _ledger_state(ledger) == before

        assert _stored_ledger() == ("first", 0, 0, ["e1"])
        assert _stored_events(NotedLedger) == []

    def test_a_ledger_changed_and_not_saved_stays_changed(self, jobs, ledgers, refused):
        refused("unsaved")

        with UnitOfWork():
            ledger = ledgers.get("L")

            _refuse_claim(jobs)

            assert ledger.claims == 1
            assert ledger.state_.is_changed is True

        assert _stored_ledger() == ("first", 0, 0, ["e1"])

    def test_a_ledger_the_unit_of_work_did_not_hold_can_be_saved_after_a_rollback(
        self, test_domain, jobs, ledgers, refused, monkeypatch
    ):
        refused("noted")
        loaded = []
        get = type(ledgers).get

        def record(repo, identifier):
            aggregate = get(repo, identifier)
            if isinstance(aggregate, NotedLedger):
                loaded.append(aggregate)
            return aggregate

        uow = UnitOfWork()
        uow.start()
        try:
            with monkeypatch.context() as patched:
                patched.setattr(type(ledgers), "get", record)
                _refuse_claim(jobs)
        finally:
            uow.rollback()
        (ledger,) = loaded
        assert (ledger._version, ledger._next_version) == (0, 1)
        ledger.name = "mine"
        ledgers.add(ledger)

        name, _, version, _ = _stored_ledger()
        assert (name, version) == ("mine", 1)

    def test_a_refused_claim_of_a_projection_restores_the_ledger(
        self, test_domain, jobs, ledgers
    ):
        rows = test_domain.repository_for(ClaimRow)
        rows.add(ClaimRow(id="a", seq=0, status=RowStatus(name="ready", note="noted")))
        rows.add(
            ClaimRow(id="b", seq=1, status=RowStatus(name="ready", note="blocked"))
        )

        with UnitOfWork():
            ledger = ledgers.get("L")
            ledger.name = "mine"
            ledgers.add(ledger)
            before = _ledger_state(ledger)

            with pytest.raises(ValidationError):
                rows._dao.claim(
                    Q(status__name="ready"),
                    {"status__name": "claimed"},
                    limit=5,
                    order_by="seq",
                )

            assert _ledger_state(ledger) == before

        assert _stored_ledger() == ("mine", 0, 1, ["e1"])
        assert _stored_events(NotedLedger) == []

    @pytest.fixture
    def attach(self, ledgers, monkeypatch):
        """Return children of the caller, and make the note ``attach`` save them in the ledger."""
        seal = LedgerSeal(id="s1")
        entry = LedgerEntry(id="e2", marks=[EntryMark(id="m2")])
        owners = []

        def attach():
            ledger = ledgers.get("L")
            owners.append(ledger)
            ledger.seal = seal
            ledger.entries.append(entry)
            ledgers.add(ledger)

        monkeypatch.setitem(CLAIM_ACTIONS, "attach", attach)
        return seal, entry, owners

    @pytest.mark.parametrize("rolled_back", [False, True])
    def test_a_child_of_the_caller_can_be_attached_again(
        self, jobs, ledgers, refused, attach, rolled_back
    ):
        refused("attach")
        seal, entry, _ = attach

        uow = UnitOfWork()
        uow.start()
        ledger = ledgers.get("L")
        _refuse_claim(jobs)
        for child in (seal, entry, entry.marks[0]):
            assert child.state_.is_new
            assert child.state_.last_save == 0
        if rolled_back:
            uow.rollback()
        ledger.seal = seal
        ledger.entries.append(entry)
        ledgers.add(ledger)
        if not rolled_back:
            uow.commit()

        assert _stored_ids(LedgerSeal) == ["s1"]
        assert _stored_ids(LedgerEntry) == ["e1", "e2"]
        assert _stored_ids(EntryMark) == ["m2"]

    def test_a_child_of_the_caller_in_an_unheld_ledger_is_new_again(
        self, jobs, ledgers, refused, attach
    ):
        refused("attach")
        seal, entry, owners = attach

        with _rolled_back_uow():
            _refuse_claim(jobs)
            for child in (seal, entry, entry.marks[0]):
                assert child.state_.is_new

        (ledger,) = owners
        ledgers.add(ledger)

        assert _stored_ids(LedgerSeal) == ["s1"]
        assert _stored_ids(LedgerEntry) == ["e1", "e2"]
        assert _stored_ids(EntryMark) == ["m2"]

    def test_a_child_removed_and_saved_before_the_claim_stays_deleted(
        self, jobs, ledgers, refused, monkeypatch
    ):
        def attach():
            ledger = ledgers.get("L")
            ledger.entries.append(entry)
            ledgers.add(ledger)

        monkeypatch.setitem(CLAIM_ACTIONS, "attach", attach)
        refused("attach")

        with UnitOfWork():
            ledger = ledgers.get("L")
            entry = ledger.entries[0]
            ledger.entries.remove(entry)
            ledgers.add(ledger)
            last_save = entry.state_.last_save

            _refuse_claim(jobs)

            assert entry.state_.is_destroyed
            assert entry.state_.last_save == last_save
            attach()

        assert _stored_ids(LedgerEntry) == ["e1"]

    def test_a_save_outside_the_unit_of_work_stays_after_a_refusal(
        self, jobs, refused, monkeypatch
    ):
        dao = current_domain.repository_for(ClaimLedger)._dao
        dao.save(ClaimLedger(id="L"))
        ledger = ClaimLedger(id="L", claims=1)

        def save_outside():
            standalone = dao.outside_uow()
            standalone.delete_all()
            standalone.save(ledger)

        monkeypatch.setitem(CLAIM_ACTIONS, "outside", save_outside)
        refused("outside")

        with UnitOfWork():
            # The row with the same id refuses this save.
            with pytest.raises(ValidationError):
                dao.save(ledger)

            _refuse_claim(jobs)

            assert ledger.state_.is_persisted
            ledger.claims = 2
            dao.save(ledger)

        assert dao.get("L").claims == 2

    def test_a_claim_that_no_invariant_refuses_commits_the_save(self, jobs, ledgers):
        jobs.add(GuardedClaimJob(id="a", seq=0, note="noted-entry"))

        with UnitOfWork():
            ledger = ledgers.get("L")
            (claimed,) = _claim_jobs(jobs)
            assert claimed.status == "claimed"
            assert ledger.claims == 1

        assert _stored_ledger() == ("first", 1, 1, ["e1", "from-claim"])
        (data,) = _stored_events(NotedLedger)
        assert data["by"] == "claim"
