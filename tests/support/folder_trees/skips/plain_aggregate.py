from protean.core.aggregate import BaseAggregate
from protean.fields import String


class Stray(BaseAggregate):
    name = String()
