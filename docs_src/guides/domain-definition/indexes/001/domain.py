from protean import Aggregate, Domain
from protean.fields import String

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
    email = String(max_length=255, required=True)
    status = String(max_length=32, default="active")


# --8<-- [end:aggregate]

domain.init()
