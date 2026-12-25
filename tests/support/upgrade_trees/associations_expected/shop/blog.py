from protean import Aggregate, Entity
from protean.fields import field


class Author(Aggregate):
    name: str | None = field(max_length=50, default=None)
    posts: list["BlogPost"] = field(via="author_uuid", default_factory=list)
    drafts: list["BlogPost"] = field(via="drafted_by", default_factory=list)


class BlogPost(Entity, part_of=Author):
    title: str | None = field(max_length=100, default=None)
