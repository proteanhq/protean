# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(min_length=2, max_length=50, sanitize=True)


# --8<-- [end:full]

domain.init()
