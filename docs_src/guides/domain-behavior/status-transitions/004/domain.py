from enum import Enum

from protean import Aggregate, Domain, Event, apply
from protean.fields import field

domain = Domain()


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"


# --8<-- [start:es_order]
class OrderPlaced(Event, part_of="Order"):
    order_id: str


class Order(Aggregate, event_sourced=True):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
        default=OrderStatus.DRAFT,
    )

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id))

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.id = event.order_id
        self.status = "PLACED"  # Validated on atomic_change exit


# --8<-- [end:es_order]

domain.init()
