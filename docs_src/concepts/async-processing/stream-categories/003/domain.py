from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import Identifier

domain = Domain(name="ecommerce")


class Order(Aggregate): ...


# --8<-- [start:default_handler]
class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)


handled_orders = []


class OrderEventHandler(EventHandler, part_of=Order):
    # Subscribes to Order's stream category ("ecommerce::order")

    @handle(OrderPlaced)
    def handle_order_placed(self, event):
        handled_orders.append(event.order_id)


# --8<-- [end:default_handler]


# --8<-- [start:explicit_handler]
report = []


class OrderReportHandler(EventHandler, part_of=Order, stream_category="all_orders"):
    # Subscribes to "ecommerce::all_orders" instead of Order's default

    @handle("$any")
    def record(self, event):
        report.append(event.to_dict())


# --8<-- [end:explicit_handler]

domain.init()
