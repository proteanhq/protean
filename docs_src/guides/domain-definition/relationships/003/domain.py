from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Publishing")


class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list["Comment"] = field(default_factory=list)


# --8<-- [start:entity]
class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=50, default=None)


# --8<-- [end:entity]

domain.init()
