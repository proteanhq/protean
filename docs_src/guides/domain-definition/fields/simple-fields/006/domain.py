# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str | None = field(max_length=255, default=None)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# --8<-- [end:full]

domain.init()
