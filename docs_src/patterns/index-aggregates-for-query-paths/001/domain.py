from protean import Aggregate, Domain

domain = Domain(name="IndexedOutbox")

# --8<-- [start:outbox]
from protean import Index, Q
from protean.fields import field


class Outbox(
    Aggregate,
    indexes=[
        Index(
            "status",
            "priority",
            desc=("priority",),
            where=Q(status__in=["pending", "failed"]),
            name="ix_active",
        ),
        Index("message_id", unique=True),
        Index("correlation_id"),
    ],
):
    message_id: str = field(max_length=255)
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    correlation_id: str | None = field(max_length=255, default=None)


# --8<-- [end:outbox]


domain.init()
