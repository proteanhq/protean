from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")


# --8<-- [start:aggregate]
class Customer(Aggregate, fact_events=True):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=255, default=None)


# --8<-- [end:aggregate]

domain.init()
