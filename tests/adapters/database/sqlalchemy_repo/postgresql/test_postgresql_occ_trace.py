"""The SQLAlchemy OCC commit path emits the trace the spec checks (:issue:`#1382`).

The version-guarded ``update`` performs the compare-and-set that ``specs/OCC.tla``
models. A standalone update flushes ``UPDATE ... SET _version = base + 1 WHERE
_version = base``. When the row's live version has already moved past the base,
the version check raises ``ExpectedVersionError``. With the recorder active, the
adapter emits each of those decisions with the raw values the spec names.

A test saves two stale copies of one aggregate in turn. The recorder then gets one
``committed`` that advances the version and one ``conflicted`` against the same
base. The Memory adapter records the same pair under contention.
``specs/check.sh``
validates the Memory log against ``OCC.tla``, and these tests pin that the
SQLAlchemy path emits the matching raw observations.

Most updates go through the DAO directly, so each one commits on its own
through ``SADatabase.commit``. An update inside a Unit of Work commits through
``SADatabase.commit`` too, when the Unit of Work commits.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from protean import Domain, UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.exceptions import ExpectedVersionError
from protean.fields import Auto, Integer
from protean.utils import occ_trace
from tests.shared import POSTGRES_PORT, provider_adapter

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]


class OCCTraceCounter(BaseAggregate):
    value = Integer(default=0)


class OCCTraceTally(BaseAggregate):
    id = Auto(identifier=True, increment=True)
    value = Integer(default=0)


@pytest.fixture
def trace_domain():
    domain = Domain(
        name="OCC trace",
        config={
            "identity_type": "uuid",
            "databases": {
                "default": {
                    "provider": "postgresql",
                    "database_uri": (
                        f"postgresql://postgres:postgres@localhost:{POSTGRES_PORT}/postgres"
                    ),
                }
            },
        },
    )
    domain.register(OCCTraceCounter)
    domain.register(OCCTraceTally)
    domain.init(traverse=False)

    provider = provider_adapter(domain, "default")
    with domain.domain_context():
        # ``_dao`` registers the model's table in the metadata, which create_all()
        # needs.
        domain.repository_for(OCCTraceCounter)._dao
        domain.repository_for(OCCTraceTally)._dao
        provider._metadata.create_all(provider._engine)
        try:
            yield domain
        finally:
            provider._metadata.drop_all(provider._engine)
            provider.close()


def test_update_emits_committed_then_conflicted(trace_domain):
    repo = trace_domain.repository_for(OCCTraceCounter)
    with UnitOfWork():
        seed = OCCTraceCounter(value=0)
        repo.add(seed)
    counter_id = seed.id

    # Two copies loaded at the same version, so the second save is stale.
    first = repo.get(counter_id)
    second = repo.get(counter_id)

    with occ_trace.capture() as events:
        first.value = 10
        repo._dao.save(first)
        second.value = 20
        with pytest.raises(ExpectedVersionError):
            repo._dao.save(second)  # This copy has base 0, and the stored version is 1.
        recorded = list(events)

    assert [e["outcome"] for e in recorded] == ["committed", "conflicted"]
    assert {e["stream"] for e in recorded} == {f"occ_trace_counter:{counter_id}"}
    # The winner advanced the stored version from base 0 to 1. The loser saw that
    # same version 1, which no longer matched its base 0.
    assert all(e["base"] == 0 for e in recorded), recorded
    assert all(e["version_after"] == 1 for e in recorded), recorded


def test_update_through_a_unit_of_work_records_its_commit(trace_domain):
    repo = trace_domain.repository_for(OCCTraceCounter)
    with UnitOfWork():
        seed = OCCTraceCounter(value=0)
        repo.add(seed)
    counter_id = seed.id

    with occ_trace.capture() as events:
        with UnitOfWork():
            counter = repo.get(counter_id)
            counter.value = 10
            repo.add(counter)
        recorded = list(events)

    assert [
        (e["stream"], e["outcome"], e["base"], e["version_after"]) for e in recorded
    ] == [(f"occ_trace_counter:{counter_id}", "committed", 0, 1)], recorded


def test_an_update_to_a_row_inserted_in_the_same_unit_of_work_records_nothing(
    trace_domain,
):
    """The version check finds no stored version for a row the Unit of Work inserted.

    A second save of it therefore records no ``committed`` that the stored row
    would contradict.
    """
    repo = trace_domain.repository_for(OCCTraceCounter)

    with occ_trace.capture() as events:
        with UnitOfWork():
            counter = OCCTraceCounter(value=0)
            repo.add(counter)
            counter.value = 1
            repo.add(counter)
        recorded = list(events)

    assert recorded == [], recorded
    stored = repo.get(counter.id)
    assert (stored.value, stored._version) == (1, 0)


def test_an_update_to_an_inserted_row_with_a_database_assigned_key_records_nothing(
    trace_domain,
):
    """The database assigns an ``Auto(increment=True)`` key at flush, after the insert.

    The update still finds the row the Unit of Work inserted.
    """
    repo = trace_domain.repository_for(OCCTraceTally)

    with occ_trace.capture() as events:
        with UnitOfWork():
            tally = OCCTraceTally(value=0)
            repo.add(tally)
            assert tally.id is not None
            tally.value = 1
            repo.add(tally)
        recorded = list(events)

    assert recorded == [], recorded
    stored = repo.get(tally.id)
    assert (stored.value, stored._version) == (1, 0)


def test_a_rejected_insert_if_absent_leaves_later_updates_of_the_row_checked(
    trace_domain,
):
    """A rejected ``insert_if_absent`` rolls back only its savepoint and inserts nothing."""
    repo = trace_domain.repository_for(OCCTraceCounter)
    adapter = repo._dao._adapter
    provider = provider_adapter(trace_domain, "default")
    (counter_id,) = _seed_counters(trace_domain, 1)

    with occ_trace.capture() as events:
        session = provider.new_session()
        try:
            duplicate = adapter.database_model_cls.from_entity(
                OCCTraceCounter(id=counter_id, value=9)
            )
            with pytest.raises(IntegrityError):
                adapter.insert_if_absent(session, duplicate)
            _stage_updates(trace_domain, session, [counter_id])
            provider.commit(session)
        finally:
            session.close()
        recorded = list(events)

    assert [
        (e["stream"], e["outcome"], e["base"], e["version_after"]) for e in recorded
    ] == [(f"occ_trace_counter:{counter_id}", "committed", 0, 1)], recorded


def _provoke_standalone_flush_conflict(domain, monkeypatch):
    """Return a ``save()`` call whose flush meets a version conflict outside any Unit of Work.

    A standalone ``update`` commits right after its read. A single thread cannot
    run another write between the two. The helper wraps ``SADatabase.commit`` for
    the session that holds the pending update and bumps the version out-of-band
    between the read and the flush. The flush's ``WHERE _version = 0`` then always
    matches zero rows. ``test_flush_time_version_conflict_raises_expected_version_error``
    does the same on the Unit of Work path.
    """
    repo = domain.repository_for(OCCTraceCounter)
    with UnitOfWork():
        seed = OCCTraceCounter(value=0)
        repo.add(seed)
    counter_id = seed.id

    entity = repo.get(counter_id)  # The read runs at version 0, before the patch.
    entity.value = 7

    provider = provider_adapter(domain, "default")
    provider_cls = type(provider)
    real_commit = provider_cls.commit

    def bump_then_commit(self, session):
        if not session.dirty:
            return real_commit(self, session)
        with provider._engine.connect() as other:
            other.execute(
                text(
                    "UPDATE occ_trace_counter SET _version = _version + 1 WHERE id = :id"
                ),
                {"id": str(counter_id)},
            )
            other.commit()
        return real_commit(self, session)

    monkeypatch.setattr(provider_cls, "commit", bump_then_commit)
    return counter_id, lambda: repo._dao.save(entity)


def test_standalone_flush_conflict_raises_expected_version_error(
    trace_domain, monkeypatch
):
    """``save()`` raises ``ExpectedVersionError`` when a standalone flush loses the version race.

    SQLAlchemy raises ``StaleDataError``, and the adapter replaces it with
    ``ExpectedVersionError``. Callers then see the same error as on the UoW, flush,
    fetch and count paths (:issue:`#1382`).
    """
    _, do_save = _provoke_standalone_flush_conflict(trace_domain, monkeypatch)
    with pytest.raises(ExpectedVersionError):
        do_save()  # No capture is active, so only the translation runs.


def test_standalone_flush_conflict_is_recorded_as_a_conflict(trace_domain, monkeypatch):
    """The losing standalone writer records ``conflicted`` against its base.

    The adapter rolled the row back and closed the connection. The resulting
    version is unknown, so the event records ``None`` (:issue:`#1382`).
    """
    counter_id, do_save = _provoke_standalone_flush_conflict(trace_domain, monkeypatch)
    with occ_trace.capture() as events:
        with pytest.raises(ExpectedVersionError):
            do_save()
        recorded = list(events)

    assert [e["outcome"] for e in recorded] == ["conflicted"]
    assert recorded[0]["stream"] == f"occ_trace_counter:{counter_id}"
    assert recorded[0]["base"] == 0
    assert recorded[0]["version_after"] is None


def test_a_stale_update_through_a_unit_of_work_records_its_conflict(trace_domain):
    repo = trace_domain.repository_for(OCCTraceCounter)
    with UnitOfWork():
        seed = OCCTraceCounter(value=0)
        repo.add(seed)
    stale = repo.get(seed.id)

    with occ_trace.capture() as events:
        with UnitOfWork():
            fresh = repo.get(seed.id)
            fresh.value = 1
            repo.add(fresh)
        with pytest.raises(ExpectedVersionError):
            with UnitOfWork():
                stale.value = 2
                repo.add(stale)
        recorded = list(events)

    assert [(e["outcome"], e["base"], e["version_after"]) for e in recorded] == [
        ("committed", 0, 1),
        ("conflicted", 0, 1),
    ], recorded
    assert {e["stream"] for e in recorded} == {f"occ_trace_counter:{seed.id}"}


def _seed_counters(domain, count):
    repo = domain.repository_for(OCCTraceCounter)
    with UnitOfWork():
        counters = [OCCTraceCounter(value=0) for _ in range(count)]
        for counter in counters:
            repo.add(counter)
    return [counter.id for counter in counters]


def _stage_updates(domain, session, counter_ids):
    """Version-check and stage an update of each counter from base 0.

    No statement goes to the database before the caller flushes or commits
    ``session``.
    """
    repo = domain.repository_for(OCCTraceCounter)
    adapter = repo._dao._adapter
    with session.no_autoflush:
        for counter_id in counter_ids:
            entity = repo.get(counter_id)
            entity._version = entity._next_version
            entity.value = 5
            model = adapter.database_model_cls.from_entity(entity)
            adapter.update(session, model, expected_version=0)


def _bump_version(domain, counter_id):
    provider = provider_adapter(domain, "default")
    with provider._engine.connect() as other:
        other.execute(
            text("UPDATE occ_trace_counter SET _version = _version + 1 WHERE id = :id"),
            {"id": str(counter_id)},
        )
        other.commit()


def test_a_commit_that_checked_two_rows_records_no_conflict(trace_domain):
    """SQLAlchemy does not say which row failed the version check, so ``SADatabase.commit`` records nothing."""
    provider = provider_adapter(trace_domain, "default")
    first_id, second_id = _seed_counters(trace_domain, 2)

    with occ_trace.capture() as events:
        session = provider.new_session()
        try:
            _stage_updates(trace_domain, session, [first_id, second_id])
            _bump_version(trace_domain, first_id)
            with pytest.raises(ExpectedVersionError):
                provider.commit(session)
        finally:
            provider.rollback(session)
            session.close()
        recorded = list(events)

    assert recorded == [], recorded


@pytest.mark.parametrize("end", ["commit", "flush"])
def test_a_stale_session_that_checked_one_row_records_its_conflict(trace_domain, end):
    provider = provider_adapter(trace_domain, "default")
    (counter_id,) = _seed_counters(trace_domain, 1)

    with occ_trace.capture() as events:
        session = provider.new_session()
        try:
            _stage_updates(trace_domain, session, [counter_id])
            _bump_version(trace_domain, counter_id)
            with pytest.raises(ExpectedVersionError):
                getattr(provider, end)(session)
        finally:
            provider.rollback(session)
            session.close()
        recorded = list(events)

    assert [
        (e["stream"], e["base"], e["outcome"], e["version_after"]) for e in recorded
    ] == [(f"occ_trace_counter:{counter_id}", 0, "conflicted", None)]
