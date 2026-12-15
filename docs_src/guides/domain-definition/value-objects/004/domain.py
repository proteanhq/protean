from protean import Domain, ValueObject
from protean.fields import DateTime, Float

domain = Domain(name="Scheduling")


# --8<-- [start:value_object]
from datetime import datetime


class Duration(ValueObject):
    start: DateTime(required=True)
    end: DateTime(required=True)
    total_seconds: Float()

    @classmethod
    def between(
        cls, start: datetime, end: datetime, total_seconds: float | None = None
    ) -> "Duration":
        if total_seconds is None:
            total_seconds = (end - start).total_seconds()
        return cls(start=start, end=end, total_seconds=total_seconds)


# --8<-- [end:value_object]

domain.init()
