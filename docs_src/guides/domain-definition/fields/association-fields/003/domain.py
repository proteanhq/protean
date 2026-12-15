from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Reference, String

domain = Domain(name="Blog")


# --8<-- [start:explicit_reference]
class Post(Aggregate):
    title: String(max_length=100)
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(max_length=500)
    post = Reference(Post)  # Explicit reference field


# --8<-- [end:explicit_reference]

domain.init()
