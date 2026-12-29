from protean import Aggregate, Domain
from protean.fields import Auto, field

domain = Domain(name="Metering")


# --8<-- [start:aggregate]
class Reading(Aggregate):
    reading_id: Auto(identifier=True, identity_type="integer")
    value: str | None = field(max_length=50, default=None)


# --8<-- [end:aggregate]

domain.init()
