# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import DateTime, String

domain = Domain()


class Post(Aggregate):
    title: String(max_length=255)
    created_at: DateTime(default=lambda: datetime.now(UTC))


# --8<-- [end:full]

domain.init()
