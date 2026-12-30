# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")


class Customer(Aggregate):
    name: str = field(max_length=100)


# --8<-- [end:aggregate]

domain.init()
