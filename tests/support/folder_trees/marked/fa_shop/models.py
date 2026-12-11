from protean.core.aggregate import BaseAggregate
from protean.fields import String


class Marked(BaseAggregate):
    __protean_framework_built__ = True

    name = String()
