# --8<-- [start:aggregate]
from protean import Aggregate, Domain, Event, apply
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    total: Float(required=True)


class OrderCancelled(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate, event_sourced=True):
    status: String(default="draft")
    total: Float(default=0.0)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id, total=self.total))

    @apply
    def placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.status = "placed"
        self.total = event.total

    @apply
    def cancelled(self, event: OrderCancelled):
        self.status = "cancelled"


# --8<-- [end:aggregate]

domain.init()
