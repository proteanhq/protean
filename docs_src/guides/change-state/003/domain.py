# --8<-- [start:full]
from protean import Aggregate, Domain, Event
from protean.fields import Boolean, Identifier, String, Text

domain = Domain()


class Post(Aggregate):
    title: String(required=True, max_length=100)
    body: Text()
    published: Boolean(default=False)

    def publish(self):
        self.published = True
        self.raise_(PostPublished(post_id=self.id, body=self.body))


class PostPublished(Event, part_of=Post):
    post_id: Identifier(required=True)
    body: Text()


# --8<-- [end:full]

domain.init()
