import datetime

from protean import Aggregate, Domain

domain = Domain(name="Ordering")


# --8<-- [start:annotation_style]
class Order(Aggregate):
    placed_at: datetime.datetime


# --8<-- [end:annotation_style]

domain.init()
