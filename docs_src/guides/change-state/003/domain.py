# --8<-- [start:full]
from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str = field(max_length=100)
    body: str | None = None
    published: bool = False

    def publish(self):
        self.published = True
        self.raise_(PostPublished(post_id=self.id, body=self.body))


class PostPublished(Event, part_of=Post):
    post_id: str
    body: str | None = None


# --8<-- [end:full]

domain.init()
