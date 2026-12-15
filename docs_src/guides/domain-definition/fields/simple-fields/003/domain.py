# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain()


class Person(Aggregate):
    name: String(max_length=255)
    age: Integer(required=True)


# --8<-- [end:full]

domain.init()
