from protean import Aggregate, Domain, Index, Q
from protean.fields import field

domain = Domain(name="Tasks")


# --8<-- [start:aggregate]
ACTIVE_TASKS = Index(
    "status",
    "priority",
    desc=("priority",),
    where=Q(status__in=["pending", "failed"]),
    name="ix_active",
)


class Task(Aggregate, indexes=[ACTIVE_TASKS, Index("correlation_id")]):
    status: str | None = field(max_length=32, default=None)
    priority: int = 0
    correlation_id: str | None = field(max_length=64, default=None)


# --8<-- [end:aggregate]

domain.init()
