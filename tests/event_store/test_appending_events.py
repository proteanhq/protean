from uuid import uuid4

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields.basic import Identifier
from protean.utils.eventing import Message


class UserLoggedIn(Event, part_of="User"):
    user_id = Identifier(identifier=True)


class User(Aggregate, event_sourced=True, stream_category="authentication"):
    user_id = Identifier(identifier=True)

    @apply
    def on_logged_in(self, event: UserLoggedIn):
        self.user_id = event.user_id


@pytest.mark.eventstore
def test_appending_raw_events(test_domain):
    test_domain.register(User)
    test_domain.register(UserLoggedIn)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    user = User(user_id=identifier)
    user.raise_(UserLoggedIn(user_id=identifier))
    event = user._events[0]
    test_domain.repository_for(User).add(user)

    messages = test_domain.event_store.read("test::authentication")

    assert len(messages) == 1

    message = messages[0]
    assert isinstance(message, Message)

    assert message.metadata.headers.stream == f"test::authentication-{identifier}"
    assert message.metadata.domain.kind == "EVENT"
    assert message.data == event.payload
    # The envelope stays out of the comparison because the message's envelope carries a checksum.
    assert message.metadata.domain.fqn == event._metadata.domain.fqn
    assert message.metadata.domain.kind == event._metadata.domain.kind
    assert message.metadata.headers.stream == event._metadata.headers.stream
    assert message.metadata.headers == event._metadata.headers
