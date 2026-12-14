from protean.adapters.broker.inline import InlineBroker
from protean.core.aggregate import BaseAggregate
from protean.fields import String

__all__ = ["InlineBroker", "UnparseableOrder"]


class UnparseableOrder(BaseAggregate):
    name = String(max_length=50)
