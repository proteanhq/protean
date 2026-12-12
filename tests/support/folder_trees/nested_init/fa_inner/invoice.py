from protean.core.aggregate import BaseAggregate
from protean.fields import String


class Invoice(BaseAggregate):
    number = String()
