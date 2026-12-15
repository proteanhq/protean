# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import DateTime, HasMany, HasOne, Integer, Reference, String

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: String(max_length=50)
    created_at: DateTime(default=utc_now)

    stats = HasOne("Statistic")
    comments = HasMany("Comment")


class Statistic(Entity, part_of=Post):
    likes: Integer()
    dislikes: Integer()
    post = Reference(Post)


class Comment(Entity, part_of=Post):
    content: String(max_length=500)
    post = Reference(Post)
    added_at: DateTime()


# --8<-- [end:full]

publishing.init()
