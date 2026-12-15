# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    name: String(required=True)
    email: String(unique=True)


# --8<-- [end:full]

domain.init()
