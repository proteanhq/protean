from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Blogging")


# --8<-- [start:aggregate]
class Blog(Aggregate):
    title: str | None = field(max_length=100, default=None)
    settings: "BlogSettings | None" = None


class BlogSettings(Entity, part_of=Blog):
    theme: str | None = field(max_length=50, default=None)
    allow_comments: bool = True


# --8<-- [end:aggregate]

domain.init()
