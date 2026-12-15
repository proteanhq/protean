# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Sales")


class Customer(Aggregate):
    name: String(max_length=100, required=True)


# --8<-- [end:aggregate]

domain.init()
