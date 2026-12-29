import pytest

from protean import Aggregate


class User(Aggregate, event_sourced=True):
    name: str | None = None
    age: int | None = None


class AdminUser(Aggregate, event_sourced=True):
    name: str | None = None


class Person(Aggregate, event_sourced=True, stream_category="people"):
    name: str | None = None
    age: int | None = None


class Adult(Aggregate, event_sourced=True):
    name: str | None = None
    age: int | None = None


class Child(Aggregate, event_sourced=True, stream_category="children"):
    name: str | None = None
    age: int | None = None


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
    test_domain.register(Adult)

    assert Adult.meta_.stream_category == "test::adult"

    test_domain.register(Child)

    assert Child.meta_.stream_category == "test::children"
