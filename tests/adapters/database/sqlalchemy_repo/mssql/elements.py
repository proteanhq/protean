from protean import Aggregate
from protean.fields import DateTime, Integer, String


class MssqlTestEntity(Aggregate):
    name: String(max_length=50)
    description: String(max_length=200)
    age: Integer()


class MssqlTimestampedEntity(Aggregate):
    label: String(max_length=50)
    occurred_at: DateTime()
