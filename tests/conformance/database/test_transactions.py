from datetime import datetime

import pytest

from protean import Aggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import DateTime, Integer, String
from protean.port.database import DatabaseCapabilities


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
    created_at: DateTime(default=datetime.now())


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestBasicTransactions:
    def test_successful_commit(self, test_domain):
        person = Person(first_name="John", last_name="Doe", age=25)

        with UnitOfWork():
            test_domain.repository_for(Person).add(person)

        retrieved_person = test_domain.repository_for(Person).get(person.id)
        assert retrieved_person.first_name == "John"
        assert retrieved_person.last_name == "Doe"

    def test_multiple_operations_in_transaction(self, test_domain):
        person1 = Person(first_name="Alice", last_name="Smith", age=28)
        person2 = Person(first_name="Bob", last_name="Jones", age=32)

        with UnitOfWork():
            test_domain.repository_for(Person).add(person1)
            test_domain.repository_for(Person).add(person2)

        all_persons = test_domain.repository_for(Person).query.all()
        assert len(all_persons) == 2

        names = [p.first_name for p in all_persons]
        assert "Alice" in names
        assert "Bob" in names


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestFlushBeforeCommit:
    def test_an_insert_flushes_nothing_before_the_commit(
        self, test_domain, monkeypatch
    ):
        adapter_cls = type(test_domain.repository_for(Person)._dao.provider._adapter)
        # The memory adapter flushes early through its own method.
        methods = [
            name
            for name in ("flush", "_flush_without_hold")
            if hasattr(adapter_cls, name)
        ]
        flushes = []

        def recording(name, original):
            def record(self, *args, **kwargs):
                flushes.append(name)
                return original(self, *args, **kwargs)

            return record

        for name in methods:
            monkeypatch.setattr(
                adapter_cls, name, recording(name, getattr(adapter_cls, name))
            )

        with UnitOfWork():
            test_domain.repository_for(Person).add(
                Person(first_name="John", last_name="Doe")
            )
            # The commit flushes every session, so the list is read before it.
            assert flushes == []

        assert flushes != []


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestCommitAndRollback:
    @pytest.fixture
    def persisted_person(self, db, test_domain):
        person = Person(first_name="John", last_name="Doe")
        test_domain.repository_for(Person).add(person)
        return person

    def test_added_object_is_saved_on_commit(self, test_domain, persisted_person):
        with UnitOfWork():
            test_domain.repository_for(Person).add(
                Person(first_name="Jane", last_name="Doe")
            )

        dao = test_domain.repository_for(Person)._dao
        assert dao.query.all().total == 2

    def test_updated_object_is_saved_on_commit(self, test_domain, persisted_person):
        with UnitOfWork():
            repo = test_domain.repository_for(Person)
            person = repo.get(persisted_person.id)
            person.last_name = "Dane"
            repo.add(person)

        dao = test_domain.repository_for(Person)._dao
        assert dao.get(persisted_person.id).last_name == "Dane"

    def test_explicit_commit_saves_added_and_updated_objects(
        self, test_domain, persisted_person
    ):
        uow = UnitOfWork()
        uow.start()
        repo = test_domain.repository_for(Person)
        added = Person(first_name="Jane", last_name="Roe")
        repo.add(added)
        persisted_person.last_name = "FooBar"
        repo.add(persisted_person)

        uow.commit()

        dao = test_domain.repository_for(Person)._dao
        assert uow.in_progress is False
        assert dao.query.all().total == 2
        assert dao.get(added.id).first_name == "Jane"
        assert dao.get(persisted_person.id).last_name == "FooBar"

    def test_rollback_discards_added_and_updated_objects(
        self, test_domain, persisted_person
    ):
        uow = UnitOfWork()
        uow.start()
        repo = test_domain.repository_for(Person)
        repo.add(Person(first_name="Jane", last_name="Roe"))
        persisted_person.last_name = "FooBar"
        repo.add(persisted_person)

        uow.rollback()

        dao = test_domain.repository_for(Person)._dao
        assert uow.in_progress is False
        assert dao.query.all().total == 1
        assert dao.get(persisted_person.id).last_name == "Doe"

    def test_sessions_are_released_after_commit(self, test_domain):
        uow = UnitOfWork()
        uow.start()
        uow.get_session("default")
        assert list(uow._sessions) == ["default"]

        uow.commit()

        assert uow._sessions == {}
        assert uow.in_progress is False

    def test_sessions_are_released_after_rollback(self, test_domain):
        uow = UnitOfWork()
        uow.start()
        uow.get_session("default")
        assert list(uow._sessions) == ["default"]

        uow.rollback()

        assert uow._sessions == {}
        assert uow.in_progress is False


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestReadOutsideTheUnitOfWork:
    # MSSQL row locks block this read on a database with real transactions, so
    # the PostgreSQL and SQLite tests keep their own copy.
    def test_a_read_outside_the_unit_of_work_sees_only_committed_state(
        self, test_domain
    ):
        persisted = Person(first_name="John", last_name="Doe")
        test_domain.repository_for(Person).add(persisted)
        dao = test_domain.repository_for(Person)._dao

        with UnitOfWork():
            repo = test_domain.repository_for(Person)
            repo.add(Person(first_name="Jane", last_name="Roe"))
            persisted.last_name = "FooBar"
            repo.add(persisted)

            assert dao.outside_uow().query.all().total == 1
            assert dao.outside_uow().get(persisted.id).last_name == "Doe"

        assert dao.query.all().total == 2
        assert dao.get(persisted.id).last_name == "FooBar"
