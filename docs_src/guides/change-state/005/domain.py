# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, max_length=50)
    age: Integer(default=21)
    country: String(max_length=2)


# --8<-- [end:full]

domain.init()
