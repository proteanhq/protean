# --8<-- [start:full]
import datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: datetime.date | None = None


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)


# --8<-- [end:full]

publishing.init()
