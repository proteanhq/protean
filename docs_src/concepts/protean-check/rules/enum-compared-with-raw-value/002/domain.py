# --8<-- [start:compliant]
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import auto

domain = Domain(name="app")


class OrderStatus(Enum):
    DRAFT = "draft"
    SHIPPED = "shipped"


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    status: OrderStatus = OrderStatus.DRAFT

    def is_shipped(self) -> bool:
        return self.status == OrderStatus.SHIPPED


# --8<-- [end:compliant]

domain.init()
