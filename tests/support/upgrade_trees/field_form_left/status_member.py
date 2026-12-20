from enum import Enum

from protean.fields import String


class OrderStatus(Enum):
    PENDING = "PENDING"


class Order:
    status = String(
        max_length=20,
        min_length=1,
        sanitize=True,
        choices=OrderStatus,
        default=OrderStatus.PENDING.value,
    )
