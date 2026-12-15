from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Sales")


# --8<-- [start:aggregate]
class Customer(Aggregate, fact_events=True):
    name: String(max_length=100)
    email: String(max_length=255)


# --8<-- [end:aggregate]

domain.init()
