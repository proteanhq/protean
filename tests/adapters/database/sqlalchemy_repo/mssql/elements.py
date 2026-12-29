import datetime

from protean import Aggregate
from protean.fields import field


class MssqlTestEntity(Aggregate):
    name: str | None = field(max_length=50, default=None)
    description: str | None = field(max_length=200, default=None)
    age: int | None = None


class MssqlTimestampedEntity(Aggregate):
    label: str | None = field(max_length=50, default=None)
    occurred_at: datetime.datetime | None = None
