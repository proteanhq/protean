# --8<-- [start:aggregate]
from protean import Aggregate, Domain, Index, Q
from protean.fields import Integer, String

domain = Domain(name="Ordering")


class Order(
    Aggregate,
    indexes=[
        Index("status", "priority", desc=("priority",)),
        Index("email", unique=True),
        Index("status", where=Q(status__in=["pending", "failed"]), name="ix_active"),
    ],
):
    email: String(max_length=254)
    status: String(max_length=20)
    priority: Integer()


# --8<-- [end:aggregate]

domain.init()
