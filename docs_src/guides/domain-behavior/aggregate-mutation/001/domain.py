from protean import Aggregate, Domain, Event, apply
from protean.fields import Identifier, String

domain = Domain()


# --8<-- [start:es_order]
class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    status: String(max_length=20, default="PENDING")

    def confirm(self):
        # Don't set self.status here. Raise an event instead.
        self.raise_(OrderConfirmed(order_id=self.id))

    @apply
    def when_confirmed(self, event: OrderConfirmed):
        # State mutation happens here, triggered by raise_()
        self.status = "CONFIRMED"


# --8<-- [end:es_order]

domain.init()
