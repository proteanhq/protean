import logging
import threading

import pytest

from protean.adapters.database.memory import MemoryModel
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.index import Index
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError, ValidationError
from protean.fields import Auto, Identifier, String
from protean.infra.dao import DAO
from tests.shared import provider_adapter


class KeyedRow(BaseAggregate):
    key: String(max_length=50)
    note: String(max_length=50)


class AutoKeyedRow(BaseAggregate):
    id: Auto(identifier=True, increment=True)
    key: String(max_length=50)
    note: String(max_length=50)


class UpperKeyedRow(BaseAggregate):
    key: String(max_length=50)


class UpperKeyedRowModel(MemoryModel):
    @classmethod
    def from_entity(cls, entity):
        record = cls._entity_to_dict(entity)
        record["key"] = record["key"].upper()
        return record


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(KeyedRow, indexes=[Index("key", unique=True)])
    test_domain.register(AutoKeyedRow, indexes=[Index("key", unique=True)])
    test_domain.register(UpperKeyedRow, indexes=[Index("key", unique=True)])
    test_domain.register_database_model(UpperKeyedRowModel, part_of=UpperKeyedRow)
    test_domain.init(traverse=False)


def _outside_dao(test_domain, cls):
    """Build a DAO of its own that writes outside the Unit of Work.

    The ``outside_uow`` flag would otherwise stay set on the repository's shared DAO.
    """
    repo = test_domain.repository_for(cls)
    provider = provider_adapter(test_domain, "default")
    dao = DAO(test_domain, provider, provider.dao_for(cls, repo._database_model))
    return dao.outside_uow()


def _notes_with_key(test_domain, cls, key):
    rows = test_domain.repository_for(cls).query.filter(key=key).all().items
    return sorted(r.note for r in rows)


def test_commit_drops_a_staged_row_whose_auto_identifier_was_assigned_on_save(
    test_domain,
):
    dao = test_domain.repository_for(AutoKeyedRow)._dao
    mine = AutoKeyedRow(key="k", note="mine")

    with UnitOfWork():
        assert dao.save_if_absent(mine) is mine
        assert mine.id is not None
        _outside_dao(test_domain, AutoKeyedRow).save(
            AutoKeyedRow(key="k", note="committed first")
        )

    assert _notes_with_key(test_domain, AutoKeyedRow, "k") == ["committed first"]


def test_commit_checks_the_key_the_staged_row_holds_after_a_later_save(test_domain):
    dao = test_domain.repository_for(KeyedRow)._dao
    mine = KeyedRow(key="a", note="mine")

    with UnitOfWork():
        assert dao.save_if_absent(mine) is mine
        mine.key = "b"
        dao.save(mine)
        _outside_dao(test_domain, KeyedRow).save(
            KeyedRow(key="b", note="committed first")
        )

    assert _notes_with_key(test_domain, KeyedRow, "a") == []
    assert _notes_with_key(test_domain, KeyedRow, "b") == ["committed first"]


def test_default_compares_the_key_the_database_model_stores(test_domain):
    dao = test_domain.repository_for(UpperKeyedRow)._dao
    dao.save(UpperKeyedRow(key="bolt"))

    assert dao._save_if_key_free(UpperKeyedRow(key="bolt"), apply_hooks=True) is None
    assert dao.query.filter(key="BOLT").count() == 1


def test_commit_keeps_a_row_another_writer_committed_when_the_staged_row_was_deleted(
    test_domain,
):
    dao = test_domain.repository_for(KeyedRow)._dao
    mine = KeyedRow(key="k", note="mine")

    with UnitOfWork():
        assert dao.save_if_absent(mine) is mine
        dao.delete(mine)
        _outside_dao(test_domain, KeyedRow).save(
            KeyedRow(key="k", note="committed first")
        )

    assert _notes_with_key(test_domain, KeyedRow, "k") == ["committed first"]


def test_commit_records_the_row_it_dropped(test_domain):
    dao = test_domain.repository_for(KeyedRow)._dao
    mine = KeyedRow(key="k", note="mine")

    with UnitOfWork() as uow:
        assert dao.save_if_absent(mine) is mine
        session = uow._sessions["default"]
        _outside_dao(test_domain, KeyedRow).save(
            KeyedRow(key="k", note="committed first")
        )

    assert session.dropped_rows == {(dao.schema_name, mine.id)}
    assert uow._dropped_rows == {(dao.schema_name, mine.id)}


def test_commit_that_drops_nothing_records_nothing(test_domain):
    dao = test_domain.repository_for(KeyedRow)._dao
    mine = KeyedRow(key="k", note="mine")

    with UnitOfWork() as uow:
        assert dao.save_if_absent(mine) is mine
        session = uow._sessions["default"]

    assert _notes_with_key(test_domain, KeyedRow, "k") == ["mine"]
    assert session.dropped_rows == frozenset()
    assert uow._dropped_rows == set()


def test_the_next_commit_of_the_session_resets_the_record(test_domain):
    dao = test_domain.repository_for(KeyedRow)._dao

    with UnitOfWork() as uow:
        dao.save_if_absent(KeyedRow(key="k", note="mine"))
        session = uow._sessions["default"]
        _outside_dao(test_domain, KeyedRow).save(
            KeyedRow(key="k", note="committed first")
        )
    assert len(session.dropped_rows) == 1

    session.commit()

    assert session.dropped_rows == frozenset()


def test_a_reused_unit_of_work_starts_with_no_dropped_rows(test_domain):
    dao = test_domain.repository_for(KeyedRow)._dao
    uow = UnitOfWork()

    with uow:
        dao.save_if_absent(KeyedRow(key="k", note="mine"))
        _outside_dao(test_domain, KeyedRow).save(
            KeyedRow(key="k", note="committed first")
        )
    assert len(uow._dropped_rows) == 1

    with uow:
        assert dao.save_if_absent(KeyedRow(key="other", note="mine")) is not None

    assert uow._dropped_rows == set()
    assert _notes_with_key(test_domain, KeyedRow, "other") == ["mine"]


class EmailKeyedRow(BaseAggregate):
    key: String(max_length=50)
    email: String(max_length=50, unique=True)


class UniqueKeyFieldRow(BaseAggregate):
    key: String(max_length=50, unique=True)


@pytest.fixture
def unique_field_rows(test_domain):
    test_domain.register(EmailKeyedRow, indexes=[Index("key", unique=True)])
    test_domain.register(UniqueKeyFieldRow, indexes=[Index("key", unique=True)])
    test_domain.init(traverse=False)


def test_a_unique_field_outside_the_free_key_raises(test_domain, unique_field_rows):
    dao = test_domain.repository_for(EmailKeyedRow)._dao
    dao.save(EmailKeyedRow(key="a", email="x@example.com"))
    clash = EmailKeyedRow(key="b", email="x@example.com")

    with pytest.raises(ValidationError) as exc:
        dao.save_if_absent(clash)

    assert "email" in exc.value.messages
    assert [row.key for row in dao.query.all().items] == ["a"]


def test_a_taken_key_on_a_unique_field_logs_no_error(
    test_domain, unique_field_rows, caplog
):
    dao = test_domain.repository_for(UniqueKeyFieldRow)._dao
    dao.save(UniqueKeyFieldRow(key="a"))
    clash = UniqueKeyFieldRow(key="a")

    with caplog.at_level(logging.ERROR, logger="protean.infra.dao"):
        assert dao.save_if_absent(clash) is None

    assert caplog.records == []
    assert clash._version == -1


def test_a_unique_field_failure_outside_the_key_logs_the_error(
    test_domain, unique_field_rows, caplog
):
    dao = test_domain.repository_for(EmailKeyedRow)._dao
    dao.save(EmailKeyedRow(key="a", email="x@example.com"))

    with caplog.at_level(logging.ERROR, logger="protean.infra.dao"):
        with pytest.raises(ValidationError):
            dao.save_if_absent(EmailKeyedRow(key="b", email="x@example.com"))

    message = (
        "Failed saving entity because "
        "{'email': [\"EmailKeyedRow with email 'x@example.com' is already present.\"]}"
    )
    assert [r.getMessage() for r in caplog.records] == [message]


class Registered(BaseEvent):
    member_id: Identifier()
    email: String(max_length=50)


class Member(BaseAggregate):
    email: String(max_length=50)
    note: String(max_length=50)

    def register(self) -> None:
        self.raise_(Registered(member_id=self.id, email=self.email))


class AutoRegistered(BaseEvent):
    auto_member_id: Identifier()


class AutoMember(BaseAggregate):
    id: Auto(identifier=True, increment=True)
    email: String(max_length=50)

    def register(self) -> None:
        self.raise_(AutoRegistered(auto_member_id=self.id))


class Noted(BaseEvent):
    bystander_id: Identifier()


class Bystander(BaseAggregate):
    name: String(max_length=50)

    def note(self) -> None:
        self.raise_(Noted(bystander_id=self.id))


@pytest.fixture
def members(test_domain):
    test_domain.register(Member, indexes=[Index("email", unique=True)])
    test_domain.register(Registered, part_of=Member)
    test_domain.register(AutoMember, indexes=[Index("email", unique=True)])
    test_domain.register(AutoRegistered, part_of=AutoMember)
    test_domain.register(Bystander)
    test_domain.register(Noted, part_of=Bystander)
    test_domain.init(traverse=False)


def _stored_events(test_domain, aggregate):
    stream = f"{type(aggregate).meta_.stream_category}-{aggregate.id}"
    return test_domain.event_store.read(stream)


def _emails(test_domain, cls, email):
    rows = test_domain.repository_for(cls).query.filter(email=email).all().items
    return sorted(r.note for r in rows)


def _register_and_lose_the_key(test_domain, cls=Member, **values):
    """Save an event-raising aggregate through ``save_if_absent`` and lose its key.

    Returns the aggregate. The Unit of Work's exit raises.
    """
    mine = cls(email="a@example.com", **values)
    with UnitOfWork():
        assert test_domain.repository_for(cls)._dao.save_if_absent(mine) is mine
        mine.register()
        _outside_dao(test_domain, cls).save(cls(email="a@example.com", **values))
    return mine


def test_a_lost_key_with_events_raises_and_stores_no_event(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            dao = test_domain.repository_for(Member)._dao
            assert dao.save_if_absent(mine) is mine
            _outside_dao(test_domain, Member).save(
                Member(email="a@example.com", note="committed first")
            )

    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_the_version_retry_of_a_lost_key_gets_none(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()
    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            test_domain.repository_for(Member)._dao.save_if_absent(mine)
            _outside_dao(test_domain, Member).save(
                Member(email="a@example.com", note="committed first")
            )

    with UnitOfWork():
        assert test_domain.repository_for(Member)._dao.save_if_absent(mine) is None

    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_an_event_raised_after_the_save_counts(test_domain, members):
    with pytest.raises(ExpectedVersionError):
        _register_and_lose_the_key(test_domain, note="mine")

    assert _emails(test_domain, Member, "a@example.com") == ["mine"]
    rows = test_domain.repository_for(Member).query.all().items
    assert len(rows) == 1
    assert len(_stored_events(test_domain, rows[0])) == 0


def test_a_lost_key_with_events_on_an_auto_identifier_raises(test_domain, members):
    mine = AutoMember(email="a@example.com")
    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            dao = test_domain.repository_for(AutoMember)._dao
            assert dao.save_if_absent(mine) is mine
            mine.register()
            _outside_dao(test_domain, AutoMember).save(
                AutoMember(email="a@example.com")
            )

    assert mine.id is not None
    assert len(_stored_events(test_domain, mine)) == 0
    assert test_domain.repository_for(AutoMember).query.all().total == 1


def test_a_lost_key_with_events_stores_nothing_of_the_unit_of_work(
    test_domain, members
):
    mine = Member(email="a@example.com", note="mine")
    mine.register()
    other = Bystander(name="other")
    other.note()

    with pytest.raises(ExpectedVersionError):
        with UnitOfWork():
            test_domain.repository_for(Bystander).add(other)
            test_domain.repository_for(Member)._dao.save_if_absent(mine)
            _outside_dao(test_domain, Member).save(
                Member(email="a@example.com", note="committed first")
            )

    assert test_domain.repository_for(Bystander).query.all().total == 0
    assert len(_stored_events(test_domain, other)) == 0
    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_a_lost_key_without_events_drops_the_row_and_commits(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    other = Bystander(name="other")

    with UnitOfWork() as uow:
        test_domain.repository_for(Bystander).add(other)
        dao = test_domain.repository_for(Member)._dao
        assert dao.save_if_absent(mine) is mine
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )

    assert uow._dropped_rows == {(dao.schema_name, mine.id)}
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]
    assert test_domain.repository_for(Bystander).query.all().total == 1


def test_a_row_the_flush_drops_stays_recorded_after_the_commit(test_domain, members):
    mine = Member(email="a@example.com", note="mine")

    with UnitOfWork() as uow:
        dao = test_domain.repository_for(Member)._dao
        dao.save_if_absent(mine)
        session = uow._sessions["default"]
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        session.flush()
        assert session.dropped_rows == {(dao.schema_name, mine.id)}
        # A second flush in the same hold keeps the first one's record.
        session.flush()
        assert session.dropped_rows == {(dao.schema_name, mine.id)}

    assert session.dropped_rows == {(dao.schema_name, mine.id)}
    assert uow._dropped_rows == {(dao.schema_name, mine.id)}


def test_a_refused_flush_drops_no_row_and_releases_the_lock(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()
    dao = test_domain.repository_for(Member)._dao

    uow = UnitOfWork()
    uow.start()
    try:
        dao.save_if_absent(mine)
        session = uow._sessions["default"]
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        with pytest.raises(ExpectedVersionError):
            session.flush()
        assert session.dropped_rows == frozenset()
        assert (dao.schema_name, mine.id) in session._db["ops"]
    finally:
        uow.rollback()

    errors = []

    def write_from_another_thread():
        try:
            with test_domain.domain_context():
                _outside_dao(test_domain, Member).save(
                    Member(email="b@example.com", note="other thread")
                )
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    worker = threading.Thread(target=write_from_another_thread, daemon=True)
    worker.start()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert errors == []
    assert _emails(test_domain, Member, "b@example.com") == ["other thread"]
