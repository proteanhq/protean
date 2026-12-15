# --8<-- [start:aggregate]
from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, String

domain = Domain(name="Publishing")


class Post(Aggregate):
    title: String(max_length=200, required=True)
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(max_length=500)


# --8<-- [end:aggregate]

domain.init()
