from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Sales")


# --8<-- [start:aggregate]
class Customer(Aggregate):
    email: String(required=True)
    name: String(max_length=100)


# --8<-- [end:aggregate]

domain.init()
