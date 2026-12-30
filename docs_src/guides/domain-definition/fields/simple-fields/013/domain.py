import datetime

from protean import Aggregate, Domain
from protean.fields import field, timestamp

domain = Domain(name="Ordering")


# --8<-- [start:timestamp]
class Order(Aggregate):
    customer: str | None = field(max_length=50, default=None)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


# --8<-- [end:timestamp]

domain.init()
