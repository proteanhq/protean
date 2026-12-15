from protean import Aggregate, Domain, Event, apply
from protean.fields import Identifier, String

domain = Domain(name="Ordering")


# --8<-- [start:place]
class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_name: String(required=True)


class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    customer_name: String(required=True)
    status: String(required=True)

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
        self.raise_(OrderConfirmed(order_id=str(self.id)))

    @apply
    def placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.status = "PLACED"

    @apply
    def confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"


# --8<-- [end:place]

domain.init()
