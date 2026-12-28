from uuid import uuid4

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import String
from protean.fields.basic import Identifier


class Registered(Event, part_of="User"):
    id = Identifier()
    name = String()
    email = String()


class Activated(Event, part_of="User"):
    id = Identifier()


class Renamed(Event, part_of="User"):
    id = Identifier()
    name = String()


class User(Aggregate, event_sourced=True):
    email = String()
    name = String()
    status = String(default="INACTIVE")

    @classmethod
    def register(cls, id, email, name):
        user = User(id=id, email=email, name=name)
        user.raise_(Registered(id=id, email=email, name=name))

        return user

    def activate(self):
        self.raise_(Activated(id=self.id))

    def rename(self, name):
        self.raise_(Renamed(id=self.id, name=name))

    @apply
    def registered(self, event: Registered) -> None:
        self.id = event.id
        self.status = "INACTIVE"

    @apply
    def activated(self, _: Activated) -> None:
        self.status = "ACTIVE"

    @apply
    def renamed(self, event: Renamed) -> None:
        self.name = event.name


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Activated)
    test_domain.register(Renamed)
    test_domain.init(traverse=False)


@pytest.mark.eventstore
def test_appending_messages_to_aggregate(test_domain):
    identifier = str(uuid4())
    user = User.register(id=identifier, email="john.doe@example.com", name="John Doe")
    test_domain.event_store.append(user._events[0])

    messages = test_domain.event_store._adapter.get_category_messages("test::user")

    assert len(messages) == 1


@pytest.mark.eventstore
def test_version_increment_on_new_event(test_domain):
    identifier = str(uuid4())
    user = User.register(id=identifier, email="john.doe@example.com", name="John Doe")
    test_domain.event_store.append(user._events[0])

    events = test_domain.event_store._adapter.get_stream_messages(
        f"test::user-{identifier}"
    )
    assert events[0]["position"] == 0

    user.activate()
    test_domain.event_store.append(user._events[1])

    events = test_domain.event_store._adapter.get_stream_messages(
        f"test::user-{identifier}"
    )
    assert events[-1]["position"] == 1

    user.rename(name="John Doe 2")
    test_domain.event_store.append(user._events[2])

    events = test_domain.event_store._adapter.get_stream_messages(
        f"test::user-{identifier}"
    )
    assert events[-1]["position"] == 2
