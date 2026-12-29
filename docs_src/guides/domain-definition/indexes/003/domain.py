from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Tasks")


# --8<-- [start:aggregate]
from protean import Index, Q


class Task(
    Aggregate,
    indexes=[
        Index("status", where=Q(status__in=["pending", "failed"]), name="ix_active"),
    ],
):
    status: str | None = field(max_length=32, default=None)


# --8<-- [end:aggregate]

domain.init()
