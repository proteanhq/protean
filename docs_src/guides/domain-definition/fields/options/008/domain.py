# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    email: String(unique=True)
    name: String(referenced_as="fullname", required=True)


# --8<-- [end:full]

domain.init()
