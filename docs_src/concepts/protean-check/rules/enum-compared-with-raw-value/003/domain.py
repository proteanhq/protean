# --8<-- [start:suppressed]
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import auto

domain = Domain(name="app")


class OrderStatus(Enum):
    DRAFT = "draft"
    SHIPPED = "shipped"


class Order(Aggregate, suppress_checks=["ENUM_COMPARED_WITH_RAW_VALUE"]):
    order_id: str = auto(identifier=True)
    status: OrderStatus = OrderStatus.DRAFT

    def is_shipped(self) -> bool:
        return self.status == "shipped"


# --8<-- [end:suppressed]

domain.init()
