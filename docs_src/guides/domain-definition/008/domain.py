# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_at: datetime = field(default_factory=utc_now)

    stats: "Statistic | None" = None
    comments: list["Comment"] = field(default_factory=list)


class Statistic(Entity, part_of=Post):
    likes: int | None = None
    dislikes: int | None = None


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    added_at: datetime | None = None


# --8<-- [end:full]

publishing.init()
