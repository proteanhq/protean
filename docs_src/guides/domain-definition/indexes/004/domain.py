from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Jobs")


# --8<-- [start:aggregate]
class Job(
    Aggregate,
    indexes=[
        Index("status", include=("priority",), name="ix_status_cover"),
    ],
):
    status: str | None = field(max_length=32, default=None)
    priority: int | None = None


# --8<-- [end:aggregate]

domain.init()
