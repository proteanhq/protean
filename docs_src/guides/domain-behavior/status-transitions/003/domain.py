from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


# --8<-- [start:idempotent]
class Order(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
            # CANCELLED is idempotent: re-entry is explicitly allowed
            OrderStatus.CANCELLED: [OrderStatus.CANCELLED],
        },
        default=OrderStatus.DRAFT,
    )


# --8<-- [end:idempotent]

domain.init()
