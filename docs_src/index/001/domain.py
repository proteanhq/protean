# --8<-- [start:post]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    current_domain,
    handle,
)
from protean.fields import Identifier, String, Text

domain = Domain()  # (1)!


class Post(Aggregate):  # (2)!
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(PostPublished(post_id=self.id, title=self.title))  # (3)!


class PostPublished(Event, part_of=Post):  # (4)!
    post_id: Identifier(required=True)
    title: String(required=True)


class PublishPost(Command, part_of=Post):  # (5)!
    title: String(max_length=100, required=True)
    body: Text(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):  # (6)!
    @handle(PublishPost)
    def publish_post(self, command: PublishPost):
        post = Post(title=command.title, body=command.body)
        post.publish()
        current_domain.repository_for(Post).add(post)  # (7)!
        return post.id


# --8<-- [end:post]

domain.init()
