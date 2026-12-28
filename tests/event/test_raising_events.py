from uuid import uuid4

import pytest

from protean import Aggregate, Event, apply
from protean.fields import String
from protean.fields.basic import Identifier


class UserLoggedIn(Event, part_of="User"):
    user_id: Identifier(identifier=True)


class User(Aggregate, event_sourced=True, stream_category="authentication"):
    id: Identifier(identifier=True)
    email: String()
    name: String()

    @apply
    def on_logged_in(self, event: UserLoggedIn) -> None:
        self.id = event.user_id


@pytest.mark.eventstore
def test_raising_event(test_domain):
    test_domain.register(User)
    test_domain.register(UserLoggedIn)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    user = User(id=identifier, email="test@example.com", name="Test User")
    user.raise_(UserLoggedIn(user_id=identifier))

    test_domain.repository_for(User).add(user)

    messages = test_domain.event_store.read("test::authentication")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::authentication-{identifier}"
