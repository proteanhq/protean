from enum import Enum

from protean import Aggregate, Domain, Event, apply
from protean.fields import auto, field

domain = Domain()


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"


# --8<-- [start:es_order]
type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId


class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
        default=OrderStatus.DRAFT,
    )

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id))

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = OrderStatus.PLACED  # Validated on atomic_change exit


# --8<-- [end:es_order]

domain.init()
