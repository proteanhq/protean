import pytest

from protean import Projection
from protean.fields import auto, field


class Person(Projection):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonWithLimit(Person, limit=500):
    pass


class PersonWithoutLimit(Person, limit=None):
    pass


class PersonWithNegativeLimit(Person, limit=-1):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)


def test_entity_query_limit_is_100_by_default(test_domain):
    test_domain.register(Person)

    assert Person.meta_.limit == 100


def test_entity_query_limit_can_be_explicitly_set_in_entity_config(test_domain):
    test_domain.register(PersonWithLimit)

    assert PersonWithLimit.meta_.limit == 500


def test_entity_query_limit_can_be_unlimited(test_domain):
    test_domain.register(PersonWithoutLimit)

    assert PersonWithoutLimit.meta_.limit is None


def test_entity_query_limit_is_unlimited_when_limit_is_set_to_negative_value(
    test_domain,
):
    test_domain.register(PersonWithNegativeLimit)

    assert PersonWithNegativeLimit.meta_.limit is None
