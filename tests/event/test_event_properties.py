import json

import pytest

from protean import Aggregate, Event, apply
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.utils.reflection import id_field


class Registered(Event, part_of="User"):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class User(Aggregate, event_sourced=True):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.user_id = event.user_id
        self.email = event.email
        self.name = event.name


class AbstractEvent(Event, abstract=True):
    foo: str = field(identifier=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.init(traverse=False)


def test_that_events_are_immutable():
    event = Registered(email="john.doe@gmail.com", name="John Doe", user_id="1234")
    with pytest.raises(IncorrectUsageError):
        event.name = "Jane Doe"


def test_that_no_id_field_is_assigned_if_event_is_marked_as_abstract(test_domain):
    assert id_field(AbstractEvent) is None


def test_event_hash(test_domain):
    user = User(user_id="1234", name="John Doe", email="john.doe@gmail.com")
    user.raise_(Registered(email="john.doe@gmail.com", name="John Doe", user_id="1234"))

    event = user._events[0]
    payload_hash = hash(json.dumps(event.payload, sort_keys=True))
    assert hash(event) == payload_hash
