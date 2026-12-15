# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import DateTime, String

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class TimeStamped(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: DateTime(default=utc_now)
    updated_at: DateTime(default=utc_now)


class User(TimeStamped, Aggregate):
    name: String(max_length=30)
    timezone: String(max_length=30)


# --8<-- [end:full]

domain.init()
