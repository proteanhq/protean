from protean import Aggregate, Domain, Index, Q
from protean.fields import Integer, String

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
    status = String(max_length=32)
    priority = Integer(default=0)
    correlation_id = String(max_length=64)


# --8<-- [end:aggregate]

domain.init()
