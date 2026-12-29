import pytest

from protean import Aggregate, Event
from protean.fields import auto, field


class User(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class UserLoggedIn(Event, part_of="User"):
    user_id: str = field(identifier=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserLoggedIn)


def test_event_does_not_have_stream_category_before_domain_init():
    assert isinstance(UserLoggedIn.meta_.part_of, str)


def test_event_has_stream_category_after_domain_init(test_domain):
    test_domain.init(traverse=False)

    assert UserLoggedIn.meta_.part_of == User
    assert UserLoggedIn.meta_.part_of.meta_.stream_category == "test::user"
