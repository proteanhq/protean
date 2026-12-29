# --8<-- [start:aggregate]
from protean import Aggregate, Domain, Index, Q
from protean.fields import field

domain = Domain(name="Ordering")


class Order(
    Aggregate,
    indexes=[
        Index("status", "priority", desc=("priority",)),
        Index("email", unique=True),
        Index("status", where=Q(status__in=["pending", "failed"]), name="ix_active"),
    ],
):
    email: str | None = field(max_length=254, default=None)
    status: str | None = field(max_length=20, default=None)
    priority: int | None = None


# --8<-- [end:aggregate]

domain.init()
