# --8<-- [start:full]
from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain()


type PostId = str


class Post(Aggregate):
    post_id: PostId = auto(identifier=True)
    title: str = field(max_length=100)
    body: str | None = None
    published: bool = False

    def publish(self):
        self.published = True
        self.raise_(PostPublished(post_id=self.post_id, body=self.body))


class PostPublished(Event, part_of=Post):
    post_id: PostId
    body: str | None = None


# --8<-- [end:full]

domain.init()
