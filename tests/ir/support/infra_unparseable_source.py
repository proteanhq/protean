from protean import Aggregate
from protean.adapters.broker.inline import InlineBroker
from protean.fields import field

__all__ = ["InlineBroker", "UnparseableOrder"]


class UnparseableOrder(Aggregate):
    name: str | None = field(max_length=50, default=None)
