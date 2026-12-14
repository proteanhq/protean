from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.aggregate import apply
from protean.fields import DateTime, Identifier, String, Text
from protean.fields.basic import Boolean
from protean.utils import _utcnow_func
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

published_count = 0


class Create(Command, part_of="Post"):
    id = Identifier(identifier=True)
    topic = String()
    content = Text()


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
    is_published = Boolean(default=False)

    @classmethod
    def initialize(cls, identifier, topic, content):
        post = Post(id=identifier, topic=topic, content=content)
        post.raise_(Created(id=identifier, topic=topic, content=content))
        return post

    def publish(self):
        if not self.is_published:
            self.raise_(Published(id=self.id))

    @apply
    def created(self, event: Created):
        self.id = event.id
        self.topic = event.topic
        self.content = event.content

    @apply
    def mark_published(self, _: Published) -> None:
        self.is_published = True


class PostCommandHandler(CommandHandler):
    @handle(Create)
    def create_new_post(self, command: Create):
        post = Post.initialize(command.id, command.topic, command.content)
        current_domain.repository_for(Post).add(post)


class PostEventHandler(EventHandler, part_of=Post):
    @handle(Created)
    def check_and_publish(self, event: Created):
        repo = current_domain.repository_for(Post)
        post = repo.get(event.id)

        post.publish()
        repo.add(post)


class Metrics(EventHandler, stream_category="test::post"):
    @handle(Published)
    def record_publishing(self, _: Published) -> None:
        global published_count
        published_count += 1


@pytest.mark.eventstore
def test_nested_uow_processing(test_domain):
    global published_count
    published_count = 0

    test_domain.register(Post)
    test_domain.register(Create)
    test_domain.register(Created)
    test_domain.register(Published)
    test_domain.register(PostEventHandler)
    test_domain.register(Metrics)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    PostCommandHandler().create_new_post(
        Create(id=identifier, topic="foo", content="bar")
    )

    assert published_count == 1
