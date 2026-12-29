# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(min_length=3, max_length=50)
    age: int = field(min_value=0, max_value=120)


# --8<-- [end:full]

domain.init()
