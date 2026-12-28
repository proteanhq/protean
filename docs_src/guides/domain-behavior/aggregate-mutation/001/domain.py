from protean import Aggregate, Domain, Event, apply
from protean.fields import Identifier, String

domain = Domain()


# --8<-- [start:es_order]
class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)


class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    status: String(max_length=20, default="PENDING")

    @classmethod
    def place(cls):
        order = cls._create_new()
        order.raise_(OrderPlaced(order_id=order.id))
        return order

    def confirm(self):
        # Don't set self.status here. Raise an event instead.
        self.raise_(OrderConfirmed(order_id=self.id))

    @apply
    def when_placed(self, event: OrderPlaced):
        # The first event sets the identifier, so a replay restores it
        self.id = event.order_id

    @apply
    def when_confirmed(self, event: OrderConfirmed):
        # State mutation happens here, triggered by raise_()
        self.status = "CONFIRMED"


# --8<-- [end:es_order]

domain.init()
