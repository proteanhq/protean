import datetime
from typing import Any

from protean import Aggregate, Domain, Entity, Event
from protean.fields import auto, field

domain = Domain(name="DeltaAndFactEvents")


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)


type OrderId = str


# --8<-- [start:order_placed]
class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_email: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


# --8<-- [end:order_placed]


# --8<-- [start:combined]
class Order(Aggregate, fact_events=True):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    customer_email: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0
    placed_at: datetime.datetime | None = None

    def place(self):
        self.status = "placed"
        self.placed_at = datetime.datetime.now(datetime.UTC)
        # Delta event with specific operation semantics
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                customer_email=self.customer_email,
                items=[item.to_dict() for item in self.items],
                total=self.total,
                placed_at=self.placed_at,
            )
        )
        # Fact event is also auto-raised on persistence


# --8<-- [end:combined]

domain.init()
