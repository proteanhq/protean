import datetime

from protean import Aggregate, Domain, Index, Q

domain = Domain(name="IndexedTickets")

# --8<-- [start:ticket]
from protean.fields import Identifier, field


class Ticket(
    Aggregate,
    indexes=[
        # uniqueness invariant
        Index("email", unique=True),
        # foreign lookup
        Index("organization_id"),
        # filter + sort, over the hot subset only
        Index(
            "status",
            "created_at",
            desc=("created_at",),
            where=Q(status="open"),
            name="ix_open",
        ),
    ],
):
    email: str = field(max_length=255)
    organization_id = Identifier(required=True)
    status: str = field(max_length=32, default="open")
    created_at: datetime.datetime | None = None


# --8<-- [end:ticket]

domain.init()
