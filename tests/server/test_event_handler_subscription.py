import asyncio
import datetime

import pytest

from protean import Aggregate, Event, EventHandler
from protean.server import Engine
from protean.utils import fqn
from protean.utils.mixins import handle


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class Activated(Event, part_of="User"):
    id: str | None = None
    activated_at: datetime.datetime | None = None


class Sent(Event, part_of="User"):
    email: str | None = None
    sent_on: datetime.datetime | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


def dummy(*args):
    pass


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def send_activation_email(self, event: Registered) -> None:
        dummy(event)

    @handle(Activated)
    def provision_user(self, event: Activated) -> None:
        dummy(event)

    @handle(Activated)
    def send_welcome_email(self, event: Activated) -> None:
        dummy(event)


class EmailEventHandler(EventHandler, part_of=User, source_stream="test::email"):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


class EmailEventHandlerOnIdentityStream(
    EventHandler,
    part_of=User,
    stream_category="test::identity",
    source_stream="test::email",
):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


@pytest.fixture(autouse=True)
def setup_event_loop():
    """Set a new event loop for each test.

    The tests call asyncio from synchronous code, where no loop is set otherwise.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield
    loop.close()
    asyncio.set_event_loop(None)


@pytest.mark.parametrize(
    "handler, events, stream_category, origin_stream",
    [
        (UserEventHandler, [Registered, Activated], "test::user", None),
        (EmailEventHandler, [Sent], "test::user", "test::email"),
        (
            EmailEventHandlerOnIdentityStream,
            [Sent],
            "test::identity",
            "test::email",
        ),
    ],
    ids=["derived_from_aggregate", "source_stream", "stream_category_override"],
)
def test_event_handler_subscription(
    test_domain, handler, events, stream_category, origin_stream
):
    test_domain.register(User)
    for event in events:
        test_domain.register(event)
    test_domain.register(handler)
    test_domain.init(traverse=False)

    engine = Engine(test_domain, test_mode=True)

    assert list(engine._subscriptions) == [fqn(handler)]
    subscription = engine._subscriptions[fqn(handler)]
    assert subscription.stream_category == stream_category
    assert subscription.origin_stream == origin_stream
