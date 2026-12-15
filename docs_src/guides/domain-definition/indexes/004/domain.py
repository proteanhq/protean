from protean import Aggregate, Domain, Index
from protean.fields import Integer, String

domain = Domain(name="Jobs")


# --8<-- [start:aggregate]
class Job(
    Aggregate,
    indexes=[
        Index("status", include=("priority",), name="ix_status_cover"),
    ],
):
    status = String(max_length=32)
    priority = Integer()


# --8<-- [end:aggregate]

domain.init()
