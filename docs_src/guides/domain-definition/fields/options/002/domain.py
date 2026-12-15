# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    email: String(identifier=True)
    name: String(required=True)


# --8<-- [end:full]

domain.init()
