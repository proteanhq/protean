from unittest import mock
from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler
from protean.core.aggregate import apply
from protean.server import Engine
from protean.server.subscription.event_store_subscription import EventStoreSubscription
from protean.utils import Processing, _TypeMatcher
from protean.utils.eventing import Message
from protean.utils.mixins import handle

counter = 0


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None

    @classmethod
    def register(cls, id, email, name, password_hash):
        user = User(id=id, email=email, name=name, password_hash=password_hash)
        user.raise_(
            Registered(id=id, email=email, name=name, password_hash=password_hash)
        )

        return user

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash


def count_up():
    global counter
    counter += 1


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def send_notification(self, event: Registered) -> None:
        count_up()


@pytest.mark.asyncio
@pytest.mark.eventstore
@mock.patch("protean.server.engine.Engine.handle_message")
async def test_that_subscription_invokes_engine_handler_on_message(
    mock_handle_message, test_domain
):
    test_domain.config["event_processing"] = Processing.ASYNC.value

    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(UserEventHandler)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    user = User.register(
        id=identifier,
        email="john.doe@example.com",
        name="John Doe",
        password_hash="hash",
    )
    test_domain.repository_for(User).add(user)

    engine = Engine(test_domain, test_mode=True)
    subscription = EventStoreSubscription(engine, "test::user", UserEventHandler)
    await subscription.tick()

    mock_handle_message.assert_called_once_with(
        UserEventHandler, _TypeMatcher(Message), worker_id=mock.ANY
    )
