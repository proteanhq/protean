# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str | None = field(max_length=255, default=None)
    age: int


# --8<-- [end:full]

domain.init()
