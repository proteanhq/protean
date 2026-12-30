# --8<-- [start:full]
from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import field

domain = Domain(name="Ordering")


# 1. Define the aggregate and event
class Order(Aggregate):
    customer_name: str = field(max_length=100)
    status: str = field(max_length=20, default="DRAFT")

    def place(self):
        self.status = "PLACED"
        self.raise_(
            OrderPlaced(
                order_id=str(self.id),
                customer_name=self.customer_name,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_name: str | None = field(max_length=100, default=None)


# 2. Define a handler that reacts to the event
class OrderPlacedNotification(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def send_confirmation(self, event: OrderPlaced):
        print(f"Order {event.order_id} placed for {event.customer_name}")


# --8<-- [end:full]

domain.init()
