from protean.core.aggregate import BaseAggregate
from protean.fields import Integer

LOW = 0
FLOOR = 1


class Order(BaseAggregate):
    size = Integer(default=LOW, min_value=FLOOR)
