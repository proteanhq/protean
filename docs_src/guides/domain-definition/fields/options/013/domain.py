# --8<-- [start:full]
import datetime
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Ordering")


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Order(Aggregate):
    customer: str = field()
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)
    placed_at: datetime.datetime | None = field(init=False)

    def place(self) -> None:
        self.status = OrderStatus.PLACED
        self.placed_at = datetime.datetime.now(datetime.UTC)


# --8<-- [end:full]

domain.register(Order)
domain.init(traverse=False)
