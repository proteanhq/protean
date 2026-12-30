# --8<-- [start:aggregate]
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="Sales")

type CustomerId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str = field(max_length=100)


# --8<-- [end:aggregate]

domain.init()
