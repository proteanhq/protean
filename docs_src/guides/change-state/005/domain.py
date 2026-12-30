# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(max_length=50)
    age: int = 21
    country: str | None = field(max_length=2, default=None)


# --8<-- [end:full]

domain.init()
