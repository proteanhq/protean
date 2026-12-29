import logging
import threading

import pytest

from protean import Aggregate, Command, CommandHandler, DatabaseModel, Event, Projection
from protean.adapters.database.memory import MemoryModel
from protean.core.index import Index
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError, ValidationError
from protean.fields import auto, field
from protean.infra.dao import DAO
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class KeyedRow(Aggregate, indexes=[Index("key", unique=True)]):
    key: str | None = field(max_length=50, default=None)
    note: str | None = field(max_length=50, default=None)


class NumberKeyedRow(Aggregate, indexes=[Index("key", unique=True)]):
    id: int = field(identifier=True)
    key: str | None = field(max_length=50, default=None)
    note: str | None = field(max_length=50, default=None)


class UpperKeyedRow(Aggregate, indexes=[Index("key", unique=True)]):
    key: str | None = field(max_length=50, default=None)


class UpperKeyedRowModel(MemoryModel, DatabaseModel, part_of=UpperKeyedRow):
    @classmethod
    def from_entity(cls, entity):
        record = cls._entity_to_dict(entity)
        record["key"] = record["key"].upper()
        return record


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(KeyedRow)
    test_domain.register(NumberKeyedRow)
    test_domain.register(UpperKeyedRow)
    test_domain.register(UpperKeyedRowModel)
    test_domain.init(traverse=False)


def _outside_dao(test_domain, cls):
    """Build a DAO of its own that writes outside the Unit of Work.

    The ``outside_uow`` flag would otherwise stay set on the repository's shared DAO.
    """
    repo = test_domain.repository_for(cls)
    provider = test_domain.databases["default"]
    dao = DAO(test_domain, provider, provider._dao_for(cls, repo._database_model))
    return dao.outside_uow()


def _notes_with_key(test_domain, cls, key):
    rows = test_domain.repository_for(cls).query.filter(key=key).all().items
    return sorted(r.note for r in rows)


def test_commit_drops_a_staged_row_with_an_integer_identifier(
    test_domain,
):
    dao = test_domain.repository_for(NumberKeyedRow)._dao
    mine = NumberKeyedRow(id=1, key="k", note="mine")

    with UnitOfWork():
        assert dao.save_if_absent(mine) is mine
        _outside_dao(test_domain, NumberKeyedRow).save(
            NumberKeyedRow(id=2, key="k", note="committed first")
        )

    assert _notes_with_key(test_domain, NumberKeyedRow, "k") == ["committed first"]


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


def test_commit_drops_a_row_whose_key_a_dropped_row_keeps(test_domain):
    outside = _outside_dao(test_domain, KeyedRow)
    first = outside.save(KeyedRow(key="a", note="first"))
    second = outside.save(KeyedRow(key="c", note="second"))
    dao = test_domain.repository_for(KeyedRow)._dao

    with UnitOfWork() as uow:
        first = dao.get(first.id)
        first.key = "b"
        assert dao.save_if_absent(first) is first
        second = dao.get(second.id)
        second.key = "a"
        assert dao.save_if_absent(second) is second
        outside.save(KeyedRow(key="b", note="committed first"))

    assert uow._dropped_rows == {
        (dao.schema_name, first.id),
        (dao.schema_name, second.id),
    }
    assert _notes_with_key(test_domain, KeyedRow, "a") == ["first"]
    assert _notes_with_key(test_domain, KeyedRow, "b") == ["committed first"]
    assert _notes_with_key(test_domain, KeyedRow, "c") == ["second"]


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


class EmailKeyedRow(Aggregate, indexes=[Index("key", unique=True)]):
    key: str | None = field(max_length=50, default=None)
    email: str | None = field(max_length=50, unique=True, default=None)


class UniqueKeyFieldRow(Aggregate, indexes=[Index("key", unique=True)]):
    key: str | None = field(max_length=50, unique=True, default=None)


@pytest.fixture
def unique_field_rows(test_domain):
    test_domain.register(EmailKeyedRow)
    test_domain.register(UniqueKeyFieldRow)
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


class Member(Aggregate, indexes=[Index("email", unique=True)]):
    email: str | None = field(max_length=50, default=None)
    note: str | None = field(max_length=50, default=None)

    def register(self) -> None:
        self.raise_(Registered(member_id=self.id, email=self.email))


class Registered(Event, part_of=Member):
    member_id: str | None = None
    email: str | None = field(max_length=50, default=None)


class NumberedMember(Aggregate, indexes=[Index("email", unique=True)]):
    id: int = field(identifier=True)
    email: str | None = field(max_length=50, default=None)

    def register(self) -> None:
        self.raise_(NumberedRegistered(numbered_member_id=self.id))


class NumberedRegistered(Event, part_of=NumberedMember):
    numbered_member_id: int | None = None


class Bystander(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def note(self) -> None:
        self.raise_(Noted(bystander_id=self.id))


class Noted(Event, part_of=Bystander):
    bystander_id: str | None = None


@pytest.fixture
def members(test_domain):
    test_domain.register(Member)
    test_domain.register(Registered)
    test_domain.register(NumberedMember)
    test_domain.register(NumberedRegistered)
    test_domain.register(Bystander)
    test_domain.register(Noted)
    test_domain.init(traverse=False)


def _stored_events(test_domain, aggregate):
    stream = f"{type(aggregate).meta_.stream_category}-{aggregate.id}"
    return test_domain.event_store.read(stream)


def _emails(test_domain, cls, email):
    rows = test_domain.repository_for(cls).query.filter(email=email).all().items
    return sorted(r.note for r in rows)


def test_a_lost_key_with_events_raises_and_stores_no_event(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()

    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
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
    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
        with UnitOfWork():
            test_domain.repository_for(Member)._dao.save_if_absent(mine)
            _outside_dao(test_domain, Member).save(
                Member(email="a@example.com", note="committed first")
            )

    assert len(mine._events) == 1
    with UnitOfWork():
        assert test_domain.repository_for(Member)._dao.save_if_absent(mine) is None

    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_an_event_raised_after_the_save_counts(test_domain, members):
    mine = Member(email="a@example.com", note="mine")

    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
        with UnitOfWork():
            assert test_domain.repository_for(Member)._dao.save_if_absent(mine) is mine
            mine.register()
            _outside_dao(test_domain, Member).save(
                Member(email="a@example.com", note="committed first")
            )

    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_a_lost_key_with_events_on_an_integer_identifier_raises(test_domain, members):
    mine = NumberedMember(id=1, email="a@example.com")
    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
        with UnitOfWork():
            dao = test_domain.repository_for(NumberedMember)._dao
            assert dao.save_if_absent(mine) is mine
            mine.register()
            _outside_dao(test_domain, NumberedMember).save(
                NumberedMember(id=2, email="a@example.com")
            )

    assert len(_stored_events(test_domain, mine)) == 0
    assert test_domain.repository_for(NumberedMember).query.all().total == 1


def test_a_lost_key_with_events_stores_nothing_of_the_unit_of_work(
    test_domain, members
):
    mine = Member(email="a@example.com", note="mine")
    mine.register()
    other = Bystander(name="other")
    other.note()

    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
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


def test_a_flush_drops_no_row_and_the_commit_records_the_drop(test_domain, members):
    mine = Member(email="a@example.com", note="mine")

    with UnitOfWork() as uow:
        dao = test_domain.repository_for(Member)._dao
        dao.save_if_absent(mine)
        session = uow._sessions["default"]
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        session.flush()
        assert session.dropped_rows == frozenset()
        assert (dao.schema_name, mine.id) in session._db["ops"]

    assert session.dropped_rows == {(dao.schema_name, mine.id)}
    assert uow._dropped_rows == {(dao.schema_name, mine.id)}
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_an_event_raised_after_an_earlier_flush_counts(test_domain, members):
    mine = Member(email="a@example.com", note="mine")

    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
        with UnitOfWork():
            dao = test_domain.repository_for(Member)._dao
            assert dao.save_if_absent(mine) is mine
            _outside_dao(test_domain, Member).save(
                Member(email="a@example.com", note="committed first")
            )
            # A repository flushes like this before it saves child entities.
            dao.flush()
            mine.register()

    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_an_early_flush_raises_for_a_lost_key_with_events(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()

    uow = UnitOfWork()
    uow.start()
    try:
        dao = test_domain.repository_for(Member)._dao
        assert dao.save_if_absent(mine) is mine
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
            dao.flush()
    finally:
        uow.rollback()

    assert len(_stored_events(test_domain, mine)) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_a_save_after_an_earlier_flush_still_writes_the_staged_row(
    test_domain, members
):
    mine = Member(email="a@example.com", note="mine")

    with UnitOfWork() as uow:
        dao = test_domain.repository_for(Member)._dao
        assert dao.save_if_absent(mine) is mine
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        dao.flush()
        mine.note = "changed"
        assert test_domain.repository_for(Member).add(mine) is mine

    assert uow._dropped_rows == {(dao.schema_name, mine.id)}
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_a_free_key_with_events_stores_the_row_and_the_events(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()

    with UnitOfWork() as uow:
        assert test_domain.repository_for(Member)._dao.save_if_absent(mine) is mine

    assert uow._dropped_rows == set()
    assert len(_stored_events(test_domain, mine)) == 1
    assert _emails(test_domain, Member, "a@example.com") == ["mine"]


def test_a_session_whose_last_commit_dropped_a_row_resets_the_record(
    test_domain, members
):
    with UnitOfWork() as uow:
        test_domain.repository_for(Member)._dao.save_if_absent(
            Member(email="a@example.com", note="mine")
        )
        session = uow._sessions["default"]
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
    assert len(session.dropped_rows) == 1

    session.flush()
    session.commit()

    assert session.dropped_rows == frozenset()


class UpperIdMember(Aggregate, indexes=[Index("email", unique=True)]):
    email: str | None = field(max_length=50, default=None)

    def register(self) -> None:
        self.raise_(UpperIdRegistered(upper_id_member_id=self.id))


class UpperIdRegistered(Event, part_of=UpperIdMember):
    upper_id_member_id: str | None = None


class UpperIdMemberModel(MemoryModel, DatabaseModel, part_of=UpperIdMember):
    @classmethod
    def from_entity(cls, entity):
        record = cls._entity_to_dict(entity)
        record["id"] = record["id"].upper()
        return record


def test_a_model_that_stores_another_identifier_still_finds_the_events(
    test_domain, members
):
    test_domain.register(UpperIdMember)
    test_domain.register(UpperIdRegistered)
    test_domain.register(UpperIdMemberModel)
    test_domain.init(traverse=False)
    mine = UpperIdMember(email="a@example.com")
    mine.register()
    assert mine.id != mine.id.upper()

    with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
        with UnitOfWork():
            dao = test_domain.repository_for(UpperIdMember)._dao
            assert dao.save_if_absent(mine) is mine
            _outside_dao(test_domain, UpperIdMember).save(
                UpperIdMember(email="a@example.com")
            )

    assert len(_stored_events(test_domain, mine)) == 0
    assert test_domain.repository_for(UpperIdMember).query.all().total == 1


class MemberCard(Projection, indexes=[Index("email", unique=True)]):
    card_id: str = auto(identifier=True)
    email: str | None = field(max_length=50, default=None)
    note: str | None = field(max_length=50, default=None)


def test_a_lost_key_of_a_projection_drops_the_row(test_domain, members):
    test_domain.register(MemberCard)
    test_domain.init(traverse=False)
    mine = MemberCard(card_id="1", email="a@example.com", note="mine")

    with UnitOfWork() as uow:
        dao = test_domain.repository_for(MemberCard)._dao
        assert dao.save_if_absent(mine) is mine
        _outside_dao(test_domain, MemberCard).save(
            MemberCard(card_id="2", email="a@example.com", note="committed first")
        )

    assert uow._dropped_rows == {(dao.schema_name, "1")}
    assert _emails(test_domain, MemberCard, "a@example.com") == ["committed first"]


def test_a_refused_flush_drops_no_row_and_releases_the_lock(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()
    dao = test_domain.repository_for(Member)._dao
    errors = []

    def write_from_another_thread():
        try:
            with test_domain.domain_context():
                _outside_dao(test_domain, Member).save(
                    Member(email="b@example.com", note="other thread")
                )
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    uow = UnitOfWork()
    uow.start()
    try:
        dao.save_if_absent(mine)
        session = uow._sessions["default"]
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
            session.flush()
        assert session.dropped_rows == frozenset()
        assert (dao.schema_name, mine.id) in session._db["ops"]

        # The Unit of Work is still open, so only the refused flush could
        # still hold the lock.
        worker = threading.Thread(target=write_from_another_thread, daemon=True)
        worker.start()
        worker.join(timeout=5)
        # Checked before the rollback, which releases the lock either way.
        assert not worker.is_alive()
    finally:
        uow.rollback()

    assert errors == []
    assert _emails(test_domain, Member, "b@example.com") == ["other thread"]


attempts: list[bool] = []


class RegisterMember(Command, part_of=Member):
    member_id: str = field(identifier=True)
    email: str | None = field(max_length=50, default=None)


class RegisterMemberHandler(CommandHandler, part_of=Member):
    @handle(RegisterMember)
    def register(self, command: RegisterMember) -> None:
        member = Member(id=command.member_id, email=command.email, note="mine")
        member.register()
        saved = current_domain.repository_for(Member)._dao.save_if_absent(member)
        attempts.append(saved is not None)
        if len(attempts) == 1:
            _outside_dao(current_domain, Member).save(
                Member(email=command.email, note="committed first")
            )


def test_the_handler_version_retry_reruns_and_gets_none(test_domain, members):
    test_domain.register(RegisterMember)
    test_domain.register(RegisterMemberHandler)
    test_domain.init(traverse=False)
    attempts.clear()

    test_domain.process(RegisterMember(member_id="m1", email="a@example.com"))

    assert attempts == [True, False]
    assert len(_stored_events(test_domain, Member(id="m1", email="a@example.com"))) == 0
    assert _emails(test_domain, Member, "a@example.com") == ["committed first"]


def test_a_flush_before_the_commit_raises_for_an_earlier_lost_key(test_domain, members):
    mine = Member(email="a@example.com", note="mine")
    mine.register()

    uow = UnitOfWork()
    uow.start()
    try:
        test_domain.repository_for(Member)._dao.save_if_absent(mine)
        _outside_dao(test_domain, Member).save(
            Member(email="a@example.com", note="committed first")
        )
        with pytest.raises(ExpectedVersionError, match="Unique key already taken"):
            test_domain.repository_for(Member)._dao.flush()
    finally:
        uow.rollback()

    assert len(_stored_events(test_domain, mine)) == 0
