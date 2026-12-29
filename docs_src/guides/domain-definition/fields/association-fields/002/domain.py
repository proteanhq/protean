# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str = field(max_length=100)
    body: str | None = None
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str = field(max_length=50)
    rating: float | None = field(max_value=5, default=None)


# --8<-- [end:full]

domain.init()
