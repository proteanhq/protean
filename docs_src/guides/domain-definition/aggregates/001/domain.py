from protean import Aggregate, Domain, Event, apply
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:aggregate]
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_name: str = field(max_length=150)


class Order(Aggregate, event_sourced=True):
    customer_name: str = field(max_length=150)
    status: str = field(max_length=20, default="PENDING")

    @classmethod
    def place(cls, customer_name):
        order = cls._create_new()
        order.raise_(
            OrderPlaced(
                order_id=str(order.id),
                customer_name=customer_name,
            )
        )
        return order

    @apply
    def when_placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.status = "PENDING"


# --8<-- [end:aggregate]

domain.init()
