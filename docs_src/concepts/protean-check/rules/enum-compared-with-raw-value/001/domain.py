# --8<-- [start:flagged]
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
        # `status` holds an OrderStatus member, which never equals the text
        # "shipped" -> ENUM_COMPARED_WITH_RAW_VALUE
        return self.status == "shipped"


# --8<-- [end:flagged]

domain.init()
