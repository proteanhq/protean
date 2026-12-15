from protean import Aggregate, Domain
from protean.fields import Integer, String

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
    email = String(max_length=255, required=True)
    status = String(max_length=32, default="pending")
    priority = Integer(default=0)


# --8<-- [end:aggregate]

domain.init()
