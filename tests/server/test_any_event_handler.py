from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler, apply
from protean.server import Engine
from protean.utils.eventing import Message
from protean.utils.mixins import handle

counter = 0


def count_up():
    global counter
    counter += 1


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash


class UserEventHandler(EventHandler, part_of=User):
    @handle("$any")
    def increment(self, event: Event) -> None:
        count_up()


@pytest.mark.asyncio
async def test_that_an_event_handler_can_be_associated_with_an_all_stream(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(UserEventHandler)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    user = User(
        id=identifier,
        email="john.doe@example.com",
        name="John Doe",
        password_hash="hash",
    )
    user.raise_(
        Registered(
            id=identifier,
            email="john.doe@example.com",
            name="John Doe",
            password_hash="hash",
        )
    )
    message = Message.from_domain_object(user._events[-1])

    engine = Engine(domain=test_domain, test_mode=True)
    await engine.handle_message(UserEventHandler, message)

    assert counter == 1
