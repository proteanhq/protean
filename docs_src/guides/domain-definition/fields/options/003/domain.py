# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate
from protean.domain import Domain
from protean.fields import DateTime, String

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: String(max_length=50)
    created_at: DateTime(default=utc_now)


# --8<-- [end:full]

publishing.init()
