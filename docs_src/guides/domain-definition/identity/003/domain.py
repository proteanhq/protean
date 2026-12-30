import uuid

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Metering")


# --8<-- [start:aggregate]
class Reading(Aggregate):
    reading_id: int = field(identifier=True, default_factory=lambda: uuid.uuid4().int)
    value: str | None = field(max_length=50, default=None)


# --8<-- [end:aggregate]

domain.init()
