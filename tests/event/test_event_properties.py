import json

import pytest

from protean import Aggregate, Event, apply
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String
from protean.utils.reflection import id_field


class Registered(Event):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class User(Aggregate, event_sourced=True):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.user_id = event.user_id
        self.email = event.email
        self.name = event.name


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered, part_of=User)
    test_domain.init(traverse=False)


def test_that_events_are_immutable():
    event = Registered(email="john.doe@gmail.com", name="John Doe", user_id="1234")
    with pytest.raises(IncorrectUsageError):
        event.name = "Jane Doe"


def test_that_no_id_field_is_assigned_if_event_is_marked_as_abstract(test_domain):
    class AbstractEvent(Event, abstract=True):
        foo: String(identifier=True)

    assert id_field(AbstractEvent) is None


def test_event_hash(test_domain):
    user = User(user_id="1234", name="John Doe", email="john.doe@gmail.com")
    user.raise_(Registered(email="john.doe@gmail.com", name="John Doe", user_id="1234"))

    event = user._events[0]
    payload_hash = hash(json.dumps(event.payload, sort_keys=True))
    assert hash(event) == payload_hash
