from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Ordering")

# --8<-- [start:aggregate]
from protean import Index, Q


class Order(
    Aggregate,
    indexes=[
        Index("email", unique=True),
        Index(
            "status",
            "priority",
            desc=("priority",),
            where=Q(status__in=["pending", "failed"]),
            name="ix_active",
        ),
    ],
):
    email: str = field(max_length=255)
    status: str = field(max_length=32, default="pending")
    priority: int = 0


# --8<-- [end:aggregate]

domain.init()
