# --8<-- [start:full]
from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import Date, String

publishing = Domain()


class Post(Aggregate):
    name: String(max_length=50)
    created_on: Date()


class Comment(Entity, part_of=Post):
    content: String(max_length=500)


# --8<-- [end:full]

publishing.init()
