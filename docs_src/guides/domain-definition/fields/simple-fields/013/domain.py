from datetime import datetime

from protean import Aggregate, Domain
from protean.fields import String, timestamp

domain = Domain(name="Ordering")


# --8<-- [start:timestamp]
@domain.aggregate
class Order(Aggregate):
    customer: String(max_length=50)
    placed_at: datetime = timestamp(on="create")
    updated_at: datetime = timestamp(on="save")


# --8<-- [end:timestamp]

domain.init(traverse=False)
