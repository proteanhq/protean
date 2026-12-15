from protean import Aggregate, Domain, Event, apply
from protean.fields import Identifier, String

domain = Domain()


# --8<-- [start:es_order]
class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_name: String(max_length=150, required=True)


class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    customer_name: String(max_length=150, required=True)
    status: String(max_length=20, default="PENDING")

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

    def confirm(self):
        self.raise_(OrderConfirmed(order_id=self.id))

    @apply
    def when_placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.status = "PENDING"

    @apply
    def when_confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"


# --8<-- [end:es_order]

domain.init()
