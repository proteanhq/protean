from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Reference, String

domain = Domain(name="Publishing")


class Post(Aggregate):
    title: String(max_length=100)
    comments = HasMany("Comment")


# --8<-- [start:entity]
class Comment(Entity, part_of=Post):
    content: String(max_length=500)
    author: String(max_length=50)
    post = Reference(Post)  # Explicit reference field


# --8<-- [end:entity]

domain.init()
