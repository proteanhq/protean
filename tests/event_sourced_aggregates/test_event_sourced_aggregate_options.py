import pytest

from protean import Aggregate
from protean.fields import Integer, String


class User(Aggregate, event_sourced=True):
    name: String()
    age: Integer()


class AdminUser(Aggregate, event_sourced=True):
    name: String()


class Person(Aggregate, event_sourced=True, stream_category="people"):
    name: String()
    age: Integer()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(AdminUser)
    test_domain.register(Person)


def test_stream_category_option_of_an_event_sourced_aggregate():
    assert User.meta_.stream_category == "test::user"

    assert AdminUser.meta_.stream_category == "test::admin_user"

    assert Person.meta_.stream_category == "test::people"


def test_stream_category_option_of_an_event_sourced_aggregate_defined_via_annotation(
    test_domain,
):
    class Adult(Aggregate, event_sourced=True):
        name: String()
        age: Integer()

    test_domain.register(Adult)

    assert Adult.meta_.stream_category == "test::adult"

    class Child(Aggregate, event_sourced=True, stream_category="children"):
        name: String()
        age: Integer()

    test_domain.register(Child)

    assert Child.meta_.stream_category == "test::children"
