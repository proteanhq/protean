# --8<-- [start:full]
from protean import Aggregate, Domain

domain = Domain()


class Person(Aggregate):
    name: str


# --8<-- [end:full]

domain.init()
