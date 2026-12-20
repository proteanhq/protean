from enum import Enum

from protean.fields import String


class OrderStatus(Enum):
    PENDING = "PENDING"


class Order:
    status = String(max_length=50, choices=OrderStatus)
