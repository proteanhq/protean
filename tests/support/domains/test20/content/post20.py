from datetime import datetime

from protean import Aggregate, Entity
from protean.fields import field


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_on: datetime = field(default_factory=datetime.now)

    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
