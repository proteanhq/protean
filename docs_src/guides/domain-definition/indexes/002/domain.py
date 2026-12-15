from protean import Aggregate, Domain, Index
from protean.fields import Integer, String

domain = Domain(name="Jobs")


# --8<-- [start:aggregate]
class Job(
    Aggregate,
    indexes=[
        Index("status", "priority", desc=("priority",)),
    ],
):
    status = String(max_length=32)
    priority = Integer(default=0)


# --8<-- [end:aggregate]

domain.init()
