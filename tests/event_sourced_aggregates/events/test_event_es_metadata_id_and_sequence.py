from uuid import uuid4

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import auto, field


class UserLoggedIn(Event, part_of="User"):
    user_id: str = field(identifier=True)


class User(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None

    def login(self):
        self.raise_(UserLoggedIn(user_id=self.id))

    @apply
    def on_logged_in(self, event: UserLoggedIn):
        self.id = event.user_id


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserLoggedIn)
    test_domain.init(traverse=False)


def test_event_is_generated_with_unique_id():
    identifier = str(uuid4())
    user = User(id=identifier, email="foo@bar.com", name="Foo Bar")
    user.login()

    event = user._events[0]
    assert event._metadata.headers.id == f"test::user-{identifier}-0"
    assert event._metadata.domain.sequence_id == "0"
