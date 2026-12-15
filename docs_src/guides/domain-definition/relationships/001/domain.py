from protean import Aggregate, Domain, Entity
from protean.fields import Boolean, HasOne, String

domain = Domain(name="Blogging")


# --8<-- [start:aggregate]
class Blog(Aggregate):
    title: String(max_length=100)
    settings = HasOne("BlogSettings")


class BlogSettings(Entity, part_of=Blog):
    theme: String(max_length=50)
    allow_comments: Boolean(default=True)


# --8<-- [end:aggregate]

domain.init()
