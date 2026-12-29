# --8<-- [start:aggregate]
from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, field

domain = Domain(name="Publishing")


class Post(Aggregate):
    title: str = field(max_length=200)
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)


# --8<-- [end:aggregate]

domain.init()
