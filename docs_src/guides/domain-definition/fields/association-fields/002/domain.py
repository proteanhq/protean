# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import Float, HasMany, String, Text

domain = Domain()


class Post(Aggregate):
    title: String(required=True, max_length=100)
    body: Text()
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(required=True, max_length=50)
    rating: Float(max_value=5)


# --8<-- [end:full]

domain.init()
