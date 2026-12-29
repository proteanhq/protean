# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import HasOne, field

domain = Domain()


class Book(Aggregate):
    title: str = field(max_length=100)
    author = HasOne("Author")


class Author(Entity, part_of="Book"):
    name: str = field(max_length=50)


# --8<-- [end:full]

domain.init()
