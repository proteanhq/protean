# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    email: str = field(identifier=True, max_length=255)
    name: str


# --8<-- [end:full]

domain.init()
