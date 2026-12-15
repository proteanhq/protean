# --8<-- [start:post]
from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import Identifier, String, Text
from protean.utils.globals import current_domain

domain = Domain()  # (1)!


class Post(Aggregate):
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(PostPublished(post_id=self.id, title=self.title))  # (3)!


class PostPublished(Event, part_of="Post"):
    post_id: Identifier(required=True)
    title: String(required=True)


class CreatePost(Command, part_of="Post"):
    title: String(max_length=100, required=True)
    body: Text(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):
    @handle(CreatePost)
    def create_post(self, command: CreatePost):
        post = Post(title=command.title, body=command.body)
        current_domain.repository_for(Post).add(post)  # (7)!
        return post.id


# --8<-- [end:post]
