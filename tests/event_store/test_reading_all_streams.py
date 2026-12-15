from uuid import uuid4

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import DateTime, Identifier, String, Text
from protean.utils import _utcnow_func


class Registered(Event, part_of="User"):
    id = Identifier()
    email = String()
    name = String()


class Activated(Event, part_of="User"):
    id = Identifier(required=True)


class Renamed(Event, part_of="User"):
    id = Identifier(required=True)
    name = String(required=True, max_length=50)


class User(Aggregate, event_sourced=True):
    email = String()
    name = String(max_length=50)

    @classmethod
    def register(cls, id, email, name):
        user = User(id=id, email=email, name=name)
        user.raise_(Registered(id=id, email=email, name=name))

        return user

    def activate(self):
        self.raise_(Activated(id=self.id))

    def rename(self, name):
        self.name = name
        self.raise_(Renamed(id=self.id, name=name))

    @apply
    def on_registered(self, event: Registered):
        self.id = event.id
        self.email = event.email
        self.name = event.name

    @apply
    def on_activated(self, event: Activated):
        pass

    @apply
    def on_renamed(self, event: Renamed):
        self.name = event.name


class Created(Event, part_of="Post"):
    id = Identifier(identifier=True)
    topic = String()
    content = Text()


class Published(Event, part_of="Post"):
    id = Identifier(required=True)
    published_time = DateTime(default=_utcnow_func)


class Post(Aggregate, event_sourced=True):
    topic = String()
    content = Text()

    @classmethod
    def create(self, id, topic, content):
        post = Post(id=id, topic=topic, content=content)
        post.raise_(Created(id=id, topic=topic, content=content))

        return post

    def publish(self):
        self.raise_(Published(id=self.id))

    @apply
    def on_created(self, event: Created):
        self.id = event.id
        self.topic = event.topic
        self.content = event.content

    @apply
    def on_published(self, event: Published):
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Activated)
    test_domain.register(Renamed)

    test_domain.register(Post)
    test_domain.register(Created)
    test_domain.register(Published)

    test_domain.init(traverse=False)


@pytest.mark.eventstore
def test_reading_messages_from_all_streams(test_domain):
    user_identifier = str(uuid4())
    user = User.register(
        id=user_identifier, email="john.doe@example.com", name="John Doe"
    )
    test_domain.event_store.append(user._events[0])

    user.activate()
    test_domain.event_store.append(user._events[1])

    user.rename(name="Johnny Doe")
    test_domain.event_store.append(user._events[2])

    post_identifier = str(uuid4())
    post = Post.create(id=post_identifier, topic="Foo", content="Bar")
    test_domain.event_store.append(post._events[0])

    post.publish()
    test_domain.event_store.append(post._events[1])

    messages = test_domain.event_store.read("$all")
    assert len(messages) == 5
