# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Book(Aggregate):
    title: str | None = field(max_length=255, default=None)
    content: str


# --8<-- [end:full]

domain.init()
