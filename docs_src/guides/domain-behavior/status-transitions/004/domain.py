from enum import Enum

from protean import Aggregate, Domain, Event, apply
from protean.fields import Identifier, Status

domain = Domain()


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"


# --8<-- [start:es_order]
class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    status = Status(
        OrderStatus,
        default="DRAFT",
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
    )

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id))

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.id = event.order_id
        self.status = "PLACED"  # Validated on atomic_change exit


# --8<-- [end:es_order]

domain.init()
