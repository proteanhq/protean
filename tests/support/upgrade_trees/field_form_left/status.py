from enum import Enum

from protean.fields import Status


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Order:
    status = Status(
        OrderStatus,
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]},
        default=OrderStatus.DRAFT,
    )
