from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Reference, field

domain = Domain(name="Blog")


# --8<-- [start:explicit_reference]
class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    post = Reference(Post)  # Explicit reference field


# --8<-- [end:explicit_reference]

domain.init()
