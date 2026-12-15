# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, min_length=3, max_length=50)
    age: Integer(required=True, min_value=0, max_value=120)


# --8<-- [end:full]

domain.init()
