from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")


# --8<-- [start:aggregate]
class Customer(Aggregate):
    name: str
    nickname: str | None = field(default=None, min_length=1)


# --8<-- [end:aggregate]

domain.init()
