# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class TimeStamped(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


class User(TimeStamped, Aggregate):
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)


# --8<-- [end:full]

domain.init()
