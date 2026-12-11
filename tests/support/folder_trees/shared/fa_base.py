from protean.core.aggregate import BaseAggregate
from protean.fields import String


class Named(BaseAggregate, abstract=True):
    name = String()
