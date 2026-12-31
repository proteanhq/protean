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
from protean.fields import auto, field

domain = Domain()  # (1)!


type PostId = str


class Post(Aggregate):  # (2)!
    post_id: PostId = auto(identifier=True)
    title: str = field(max_length=100)
    body: str
    status: str = field(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(PostPublished(post_id=self.post_id, title=self.title))  # (3)!


class PostPublished(Event, part_of=Post):  # (4)!
    post_id: PostId
    title: str


class PublishPost(Command, part_of=Post):  # (5)!
    title: str = field(max_length=100)
    body: str


class PostCommandHandler(CommandHandler, part_of=Post):  # (6)!
    @handle(PublishPost)
    def publish_post(self, command: PublishPost):
        post = Post(title=command.title, body=command.body)
        post.publish()
        current_domain.repository_for(Post).add(post)  # (7)!
        return post.post_id


# --8<-- [end:post]

domain.init()
