from datetime import date

from protean.core.aggregate import BaseAggregate
from protean.fields import Date


def build():
    class Order(BaseAggregate):
        date = Date(default=date)

    return Order
