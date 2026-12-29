from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Jobs")


# --8<-- [start:aggregate]
class Job(
    Aggregate,
    indexes=[
        Index("status", "priority", desc=("priority",)),
    ],
):
    status: str | None = field(max_length=32, default=None)
    priority: int = 0


# --8<-- [end:aggregate]

domain.init()
