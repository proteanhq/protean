"""A read outside an open Unit of Work sees only committed state.

The check holds on PostgreSQL, where a reader on another connection does not wait
for an open transaction. MSSQL's default read-committed level makes that
reader wait on the uncommitted rows, so the conformance suite cannot run it on
every provider with transactions.
"""

import pytest

from protean import UnitOfWork

from .elements import Person


@pytest.mark.postgresql
class TestTransactions:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Person)
        test_domain.init(traverse=False)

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
