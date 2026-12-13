from protean import Domain

domain = Domain()


# --8<-- [start:field_form]
from enum import Enum

from protean.fields import field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


@domain.aggregate
class Order:
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
        },
    )


# --8<-- [end:field_form]


# --8<-- [start:field_form_usage]
def place_then_ship():
    order = Order()  # status = OrderStatus.DRAFT
    order.status = OrderStatus.PLACED  # OK: DRAFT → PLACED is allowed
    order.status = OrderStatus.SHIPPED  # ValidationError: PLACED → SHIPPED


# --8<-- [end:field_form_usage]
