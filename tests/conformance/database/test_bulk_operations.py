from datetime import datetime

import pytest

from protean import UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.exceptions import ObjectNotFoundError
from protean.fields import DateTime, Integer, String
from protean.infra import dao as dao_module
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Person(BaseAggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
    created_at: DateTime(default=datetime.now())


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)


def _create_musketeers(test_domain):
    dao = test_domain.repository_for(Person)._dao
    dao.create(id="1", first_name="Athos", last_name="Musketeer", age=2)
    dao.create(id="2", first_name="Porthos", last_name="Musketeer", age=3)
    dao.create(id="3", first_name="Aramis", last_name="Musketeer", age=4)
    dao.create(id="4", first_name="dArtagnan", last_name="Musketeer", age=5)
    return dao


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.BULK_OPERATIONS,
)
class TestBulkDeleteOperations:
    def test_delete_all_records_in_repository(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="1", first_name="Athos", last_name="Musketeer", age=2
        )
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Porthos", last_name="Musketeer", age=3
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Aramis", last_name="Musketeer", age=4
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="dArtagnan", last_name="Musketeer", age=5
        )

        person_records = test_domain.repository_for(Person)._dao.query.filter(Q())
        assert person_records.total == 4

        test_domain.repository_for(Person)._dao.delete_all()

        person_records = test_domain.repository_for(Person)._dao.query.filter(Q())
        assert person_records.total == 0

    def test_deleting_all_entities_of_a_type(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            first_name="Athos", last_name="Musketeer", age=2
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="Porthos", last_name="Musketeer", age=3
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="Aramis", last_name="Musketeer", age=4
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="dArtagnan", last_name="Musketeer", age=5
        )

        people = test_domain.repository_for(Person)._dao.query.all()
        assert people.total == 4

        test_domain.repository_for(Person)._dao.delete_all()

        people = test_domain.repository_for(Person)._dao.query.all()
        assert people.total == 0

    def test_deleting_all_records_of_a_type_satisfying_a_filter(self, test_domain):
        person1 = test_domain.repository_for(Person)._dao.create(
            first_name="Athos", last_name="Musketeer", age=2
        )
        person2 = test_domain.repository_for(Person)._dao.create(
            first_name="Porthos", last_name="Musketeer", age=3
        )
        person3 = test_domain.repository_for(Person)._dao.create(
            first_name="Aramis", last_name="Musketeer", age=4
        )
        person4 = test_domain.repository_for(Person)._dao.create(
            first_name="d'Artagnan", last_name="Musketeer", age=5
        )

        deleted_count = test_domain.repository_for(Person)._dao.delete_all(Q(age__gt=3))

        assert deleted_count == 2

        refreshed_person1 = test_domain.repository_for(Person)._dao.get(person1.id)
        refreshed_person2 = test_domain.repository_for(Person)._dao.get(person2.id)

        assert refreshed_person1 is not None
        assert refreshed_person2 is not None

        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(Person)._dao.get(person3.id)

        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(Person)._dao.get(person4.id)

    def test_deleting_records_satisfying_a_filter(self, test_domain):
        person1 = test_domain.repository_for(Person)._dao.create(
            id="1", first_name="Athos", last_name="Musketeer", age=2
        )
        person2 = test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Porthos", last_name="Musketeer", age=3
        )
        person3 = test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Aramis", last_name="Musketeer", age=4
        )
        person4 = test_domain.repository_for(Person)._dao.create(
            id="4", first_name="d'Artagnan", last_name="Musketeer", age=5
        )

        deleted_count = (
            test_domain.repository_for(Person)._dao.query.filter(age__gt=3).delete()
        )

        assert deleted_count == 2
        assert test_domain.repository_for(Person)._dao.query.all().total == 2

        assert test_domain.repository_for(Person)._dao.get(person1.id) is not None
        assert test_domain.repository_for(Person)._dao.get(person2.id) is not None
        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(Person)._dao.get(person3.id)

        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(Person)._dao.get(person4.id)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.BULK_OPERATIONS,
)
class TestBulkUpdateOperations:
    def test_updating_record_through_filter(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="1", first_name="Athos", last_name="Musketeer", age=2
        )
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Porthos", last_name="Musketeer", age=3
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Aramis", last_name="Musketeer", age=4
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="dArtagnan", last_name="Musketeer", age=5
        )

        updated_count = (
            test_domain.repository_for(Person)
            ._dao.query.filter(age__gt=3)
            .update(last_name="Fraud")
        )

        assert updated_count == 2

        u_person1 = test_domain.repository_for(Person)._dao.get("1")
        u_person2 = test_domain.repository_for(Person)._dao.get("2")
        u_person3 = test_domain.repository_for(Person)._dao.get("3")
        u_person4 = test_domain.repository_for(Person)._dao.get("4")
        assert u_person1.last_name == "Musketeer"
        assert u_person2.last_name == "Musketeer"
        assert u_person3.last_name == "Fraud"
        assert u_person4.last_name == "Fraud"

    def test_updating_multiple_records_through_filter_with_arg_value(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="1", first_name="Athos", last_name="Musketeer", age=2
        )
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Porthos", last_name="Musketeer", age=3
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Aramis", last_name="Musketeer", age=4
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="dArtagnan", last_name="Musketeer", age=5
        )

        updated_count = test_domain.repository_for(Person)._dao.update_all(
            Q(age__gt=3), {"last_name": "Fraud"}
        )

        assert updated_count == 2

        u_person1 = test_domain.repository_for(Person)._dao.get("1")
        u_person2 = test_domain.repository_for(Person)._dao.get("2")
        u_person3 = test_domain.repository_for(Person)._dao.get("3")
        u_person4 = test_domain.repository_for(Person)._dao.get("4")
        assert u_person1.last_name == "Musketeer"
        assert u_person2.last_name == "Musketeer"
        assert u_person3.last_name == "Fraud"
        assert u_person4.last_name == "Fraud"

    def test_update_all_with_criteria_that_match_nothing_returns_zero(
        self, test_domain
    ):
        dao = _create_musketeers(test_domain)

        assert dao.update_all(Q(age__gt=10), {"last_name": "Fraud"}) == 0
        assert {person.last_name for person in dao.query.all().items} == {"Musketeer"}

    def test_update_all_sets_several_fields(self, test_domain):
        dao = _create_musketeers(test_domain)

        assert dao.update_all(Q(age__gt=3), {"last_name": "Fraud", "age": 9}) == 2

        changed = dao.get("3")
        assert (changed.last_name, changed.age) == ("Fraud", 9)
        unchanged = dao.get("1")
        assert (unchanged.last_name, unchanged.age) == ("Musketeer", 2)

    def test_update_all_with_combined_criteria(self, test_domain):
        dao = _create_musketeers(test_domain)

        criteria = Q(age__gte=3) & Q(age__lte=4)
        assert dao.update_all(criteria, {"last_name": "Fraud"}) == 2

        frauds = dao.query.filter(last_name="Fraud").all().items
        assert {person.first_name for person in frauds} == {"Porthos", "Aramis"}
        musketeers = dao.query.filter(last_name="Musketeer").all().items
        assert {person.first_name for person in musketeers} == {"Athos", "dArtagnan"}

    @pytest.mark.requires_any(
        DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
    )
    def test_update_all_in_a_unit_of_work_is_visible_inside_it(self, test_domain):
        dao = _create_musketeers(test_domain)

        with UnitOfWork():
            assert dao.update_all(Q(age__gt=3), {"last_name": "Fraud"}) == 2
            assert dao.query.filter(last_name="Fraud").all().total == 2

        assert dao.query.filter(last_name="Fraud").all().total == 2


class DeleteTopTicket(BaseAggregate):
    # Distinct name avoids colliding on the ``ticket`` table with the different
    # ``Ticket`` aggregate in test_auto_increment_reflection.py.
    status: String(max_length=20, default="open")
    rank: Integer(default=0)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.BULK_OPERATIONS,
    DatabaseCapabilities.ORDERING,
)
class TestDeleteTop:
    # Each provider runs ``delete_top`` on its own path: one SQL statement,
    # Elasticsearch ``delete_by_query``, or a serialized delete in memory.
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(DeleteTopTicket)
        test_domain.init(traverse=False)

    @pytest.fixture
    def seeded_dao(self, test_domain, db):
        # Taking ``db`` creates the tables on SQL adapters before these inserts.
        repo = test_domain.repository_for(DeleteTopTicket)
        for i in range(7):
            repo.add(DeleteTopTicket(status="open", rank=i))
        return repo._dao

    def test_bounded_delete_returns_count(self, seeded_dao):
        deleted = seeded_dao.delete_top(Q(), limit=3)

        assert deleted == 3
        assert seeded_dao.query.count() == 4

    def test_drains_table_in_batches(self, seeded_dao):
        total = 0
        while True:
            deleted = seeded_dao.delete_top(Q(), limit=2)
            total += deleted
            if deleted < 2:
                break

        assert total == 7
        assert seeded_dao.query.count() == 0

    def test_criteria_restricts_eligible_rows(self, test_domain, db):
        repo = test_domain.repository_for(DeleteTopTicket)
        for i in range(3):
            repo.add(DeleteTopTicket(status="open", rank=i))
        for i in range(4):
            repo.add(DeleteTopTicket(status="closed", rank=i))

        deleted = repo._dao.delete_top(Q(status="closed"), limit=10)

        assert deleted == 4
        assert repo._dao.query.count() == 3

    def test_order_by_controls_which_rows_go_first(self, seeded_dao):
        seeded_dao.delete_top(Q(), limit=2, order_by="-rank")

        remaining = sorted(t.rank for t in seeded_dao.query.all().items)
        assert remaining == [0, 1, 2, 3, 4]

    def test_limit_zero_or_negative_deletes_nothing(self, seeded_dao):
        assert seeded_dao.delete_top(Q(), limit=0) == 0
        assert seeded_dao.delete_top(Q(), limit=-1) == 0
        assert seeded_dao.query.count() == 7

    @pytest.mark.requires(DatabaseCapabilities.BOUNDED_DELETE)
    def test_a_bounded_delete_provider_runs_the_dao_delete_top(
        self, seeded_dao, monkeypatch
    ):

        def fail(*args, **kwargs):
            raise AssertionError("portable_delete_top must not run")

        monkeypatch.setattr(dao_module, "portable_delete_top", fail)
        calls: list[tuple] = []
        delete_top = seeded_dao._adapter.delete_top

        def recording_delete_top(session, criteria, limit, order_by=None):
            calls.append((limit, order_by))
            return delete_top(session, criteria, limit, order_by)

        monkeypatch.setattr(seeded_dao._adapter, "delete_top", recording_delete_top)

        assert seeded_dao.delete_top(Q(), limit=2, order_by="rank") == 2
        remaining = sorted(t.rank for t in seeded_dao.query.all().items)
        assert remaining == [2, 3, 4, 5, 6]
        assert calls == [(2, "rank")]

    def test_a_provider_without_bounded_delete_runs_the_portable_delete(
        self, seeded_dao, monkeypatch
    ):
        provider_cls = type(seeded_dao.provider)
        declared = seeded_dao.provider.capabilities
        monkeypatch.setattr(
            provider_cls,
            "capabilities",
            property(lambda self: declared & ~DatabaseCapabilities.BOUNDED_DELETE),
        )

        def fail(*args, **kwargs):
            raise AssertionError("delete_top must not run without BOUNDED_DELETE")

        if hasattr(seeded_dao._adapter, "delete_top"):
            monkeypatch.setattr(seeded_dao._adapter, "delete_top", fail)
        calls: list[tuple] = []
        portable = dao_module.portable_delete_top

        def recording_portable(dao, criteria, limit, order_by=None):
            calls.append((limit, order_by))
            return portable(dao, criteria, limit, order_by)

        monkeypatch.setattr(dao_module, "portable_delete_top", recording_portable)

        assert seeded_dao.delete_top(Q(), limit=2, order_by="rank") == 2
        remaining = sorted(t.rank for t in seeded_dao.query.all().items)
        assert remaining == [2, 3, 4, 5, 6]
        assert calls == [(2, "rank")]
