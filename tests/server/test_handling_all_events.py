from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler, apply
from protean.fields import field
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


class Created(Event, part_of="Post"):
    id: str = field(identifier=True)
    topic: str | None = None
    content: str | None = None


class Post(Aggregate, event_sourced=True):
    topic: str | None = None
    content: str | None = None

    @apply
    def on_created(self, event: Created) -> None:
        self.id = event.id
        self.topic = event.topic
        self.content = event.content


class SystemMetrics(EventHandler, stream_category="$all"):
    @handle("$any")
    def increment(self, event: EventHandler) -> None:
        count_up()


@pytest.mark.asyncio
@pytest.mark.eventstore
async def test_that_any_message_can_be_handled_with_any_handler(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Post)
    test_domain.register(Created)
    test_domain.register(SystemMetrics)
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
    message1 = Message.from_domain_object(user._events[-1])

    post_identifier = str(uuid4())
    post = Post(
        id=post_identifier,
        topic="Foo",
        content="Bar",
    )
    post.raise_(Created(id=post_identifier, topic="Foo", content="Bar"))

    test_domain.event_store.append(post._events[-1])
    message2 = Message.from_domain_object(post._events[-1])

    engine = Engine(domain=test_domain, test_mode=True)
    await engine.handle_message(SystemMetrics, message1)
    await engine.handle_message(SystemMetrics, message2)

    assert counter == 2
