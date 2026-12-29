# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    email: String(identifier=True)
    name: str


# --8<-- [end:full]

domain.init()
