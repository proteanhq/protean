from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    Domain,
    current_domain,
    handle,
    use_case,
)
from protean.fields import Identifier, String, Text

domain = Domain()


# --8<-- [start:command]
class Post(Aggregate):
    title: String(max_length=100, required=True)
    body: Text(required=True)
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"


class PublishPost(Command, part_of=Post):
    post_id: Identifier(required=True)


class PostCommandHandler(CommandHandler, part_of=Post):
    @handle(PublishPost)
    def publish(self, command: PublishPost):
        repo = current_domain.repository_for(Post)
        post = repo.get(command.post_id)
        post.publish()
        repo.add(post)


# --8<-- [end:command]


# --8<-- [start:application_service]
class PostService(ApplicationService, part_of=Post):
    @use_case
    def create_post(self, title: str, body: str) -> str:
        post = Post(title=title, body=body)
        current_domain.repository_for(Post).add(post)
        return post.id


# --8<-- [end:application_service]

domain.init()
