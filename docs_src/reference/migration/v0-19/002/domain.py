# --8<-- [start:after]
import datetime

from protean import Aggregate, Domain, Event, apply
from protean.fields import Identifier, field

domain = Domain(name="Shop")


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_name: str
    placed_on: datetime.date


class Order(Aggregate, event_sourced=True):
    customer_name: str
    placed_on: datetime.date = field(default_factory=datetime.date.today)
    retries: int = 3

    @classmethod
    def place(cls, customer_name: str, placed_on: datetime.date) -> "Order":
        order = cls._create_new()
        order.raise_(
            OrderPlaced(
                order_id=order.id, customer_name=customer_name, placed_on=placed_on
            )
        )
        return order

    @apply
    def placed(self, event: OrderPlaced) -> None:
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.placed_on = event.placed_on


# --8<-- [end:after]

domain.init()
