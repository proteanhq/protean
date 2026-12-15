from datetime import datetime

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import DateTime, Integer, String
from protean.port.database import DatabaseCapabilities


class Person(BaseAggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
    created_at: DateTime(default=datetime.now())


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestAtomicTransactions:
    """Run only on providers with real database-level atomicity, which the SQL providers have."""

    def test_transaction_rollback(self, test_domain):
        person = Person(first_name="Jane", last_name="Doe", age=30)

        with pytest.raises(Exception), UnitOfWork():
            test_domain.repository_for(Person).add(person)
            raise ValueError("Forced rollback")

        all_persons = test_domain.repository_for(Person).query.all()
        assert len(all_persons) == 0

    def test_partial_transaction_rollback(self, test_domain):
        person1 = Person(first_name="Alice", last_name="Smith", age=28)
        person2 = Person(first_name="Bob", last_name="Jones", age=32)

        with pytest.raises(Exception), UnitOfWork():
            test_domain.repository_for(Person).add(person1)
            test_domain.repository_for(Person).add(person2)
            raise ValueError("Forced rollback after multiple adds")

        all_persons = test_domain.repository_for(Person).query.all()
        assert len(all_persons) == 0

    def test_successful_transaction_after_failed_one(self, test_domain):
        with pytest.raises(Exception), UnitOfWork():
            test_domain.repository_for(Person).add(
                Person(first_name="Failed", last_name="Person", age=99)
            )
            raise ValueError("Forced rollback")

        person = Person(first_name="Success", last_name="Person", age=25)
        with UnitOfWork():
            test_domain.repository_for(Person).add(person)

        all_persons = test_domain.repository_for(Person).query.all()
        assert len(all_persons) == 1
        assert all_persons.first.first_name == "Success"
