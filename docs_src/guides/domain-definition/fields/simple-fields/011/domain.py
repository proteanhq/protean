from protean import Aggregate, Domain

domain = Domain(name="Ordering")


# --8<-- [start:status]
from enum import Enum



class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Order(Aggregate):
    status: OrderStatus = OrderStatus.DRAFT


# --8<-- [end:status]

domain.init()
