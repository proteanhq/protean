from protean import Aggregate, Domain
from protean.fields import DateTime

domain = Domain(name="Ordering")


# --8<-- [start:annotation_style]
class Order(Aggregate):
    placed_at: DateTime(required=True)


# --8<-- [end:annotation_style]

domain.init()
