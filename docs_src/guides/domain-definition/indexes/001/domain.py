from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Customers")


# --8<-- [start:aggregate]
from protean import Index


class Customer(
    Aggregate,
    indexes=[
        Index("email", unique=True),
        Index("status"),
    ],
):
    email: str = field(max_length=255)
    status: str = field(max_length=32, default="active")


# --8<-- [end:aggregate]

domain.init()
