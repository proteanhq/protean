from datetime import datetime

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import DateTime, Integer, String
from protean.port.database import DatabaseCapabilities


class Person(BaseAggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
    created_at: DateTime(default=datetime.now())


class Reading(BaseAggregate):
    value: Integer()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(Reading)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestDAOOrderingFunctionality:
    def test_ordering_by_ascending(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            first_name="John", last_name="Doe", age=22
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="Jane", last_name="Doe", age=18
        )
        test_domain.repository_for(Person)._dao.create(
            first_name="Baby", last_name="Roe", age=2
        )

        people = test_domain.repository_for(Person)._dao.query.order_by("age")
        assert people is not None
        assert people.first.age == 2
        assert people.first.first_name == "Baby"

    def test_ordering_by_descending(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        people = (
            test_domain.repository_for(Person)
            ._dao.query.filter(last_name="John")
            .order_by("-age")
        )
        assert people is not None
        assert people.first.age == 7
        assert people.first.first_name == "Murdock"

    def test_ordering_with_filter_chaining(self, test_domain):
        test_domain.repository_for(Person)._dao.create(
            id="2", first_name="Murdock", age=7, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="3", first_name="Jean", age=3, last_name="John"
        )
        test_domain.repository_for(Person)._dao.create(
            id="4", first_name="Bart", age=6, last_name="Carrie"
        )

        query = (
            test_domain.repository_for(Person)
            ._dao.query.filter(last_name="John")
            .order_by("age")
        )
        people = query.all()

        assert people is not None
        assert people.total == 2
        assert people.first.id == "3"

    def test_ordering_by_id(self, test_domain):
        for counter in range(1, 5):
            test_domain.repository_for(Person)._dao.create(
                id=str(counter), first_name=f"John{counter}", last_name="Doe"
            )

        people = test_domain.repository_for(Person)._dao.query.order_by("id").all()
        assert people is not None
        assert people.first.id == "1"

        people = test_domain.repository_for(Person)._dao.query.order_by("-id").all()
        assert people.first.id == "4"


# A transaction flag selects the memory and SQL providers.
# Elasticsearch places a missing value by its own sort rules.
@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.ORDERING)
@pytest.mark.requires_any(
    DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
)
class TestNullOrdering:
    @pytest.mark.parametrize(
        "order_by, expected",
        [
            ("value", [1, 2, 3, None, None]),
            ("-value", [None, None, 3, 2, 1]),
        ],
    )
    def test_none_sorts_last_ascending_and_first_descending(
        self, test_domain, order_by, expected
    ):
        dao = test_domain.repository_for(Reading)._dao
        for value in (2, None, 3, 1, None):
            dao.create(value=value)

        readings = dao.query.order_by(order_by).all().items

        assert [reading.value for reading in readings] == expected
