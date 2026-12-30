# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_at: datetime = field(default_factory=utc_now)


# --8<-- [end:full]

publishing.init()
