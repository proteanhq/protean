from enum import Enum

from protean import Aggregate
from protean.fields import String


class OrderStatus(Enum):
    PENDING = "PENDING"


class Order(Aggregate):
    status = String(max_length=50, choices=OrderStatus)
