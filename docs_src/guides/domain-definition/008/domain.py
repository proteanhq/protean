# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import HasMany, HasOne, Reference, field

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_at: datetime = field(default_factory=utc_now)

    stats = HasOne("Statistic")
    comments = HasMany("Comment")


class Statistic(Entity, part_of=Post):
    likes: int | None = None
    dislikes: int | None = None
    post = Reference(Post)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    post = Reference(Post)
    added_at: datetime | None = None


# --8<-- [end:full]

publishing.init()
