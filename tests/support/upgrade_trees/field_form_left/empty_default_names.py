from protean import Aggregate
from protean.fields import String

EMPTY = ""


class Order(Aggregate):
    note = String(max_length=50, default=EMPTY)
    memo = String(max_length=50, default_factory=str)
