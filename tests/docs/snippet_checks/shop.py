from protean import Aggregate
from protean.fields import String


# --8<-- [start:model]
class Order(Aggregate):
    name = String()
    # --8<-- [end:model]


# --8<-- [start:other]
VALUE = 2
# --8<-- [end:other]
