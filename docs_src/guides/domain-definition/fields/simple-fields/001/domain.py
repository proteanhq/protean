# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, min_length=2, max_length=50, sanitize=True)


# --8<-- [end:full]

domain.init()
