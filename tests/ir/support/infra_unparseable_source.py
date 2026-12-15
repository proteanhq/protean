from protean import Aggregate
from protean.adapters.broker.inline import InlineBroker
from protean.fields import String

__all__ = ["InlineBroker", "UnparseableOrder"]


class UnparseableOrder(Aggregate):
    name = String(max_length=50)
