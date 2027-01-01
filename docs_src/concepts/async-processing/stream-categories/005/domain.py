from protean import Aggregate, Domain, Event, EventHandler, handle

domain = Domain(name="ecommerce")


class Order(Aggregate): ...


class OrderPlaced(Event, part_of=Order):
    order_id: str


# --8<-- [start:same_stream]
notified: list[str] = []
counted: list[str] = []


class OrderNotificationHandler(EventHandler, part_of=Order):
    # Subscription 1 to the "ecommerce::order" stream

    @handle(OrderPlaced)
    def notify(self, event):
        notified.append(event.order_id)


class OrderAnalyticsHandler(EventHandler, part_of=Order):
    # Subscription 2 to the "ecommerce::order" stream

    @handle(OrderPlaced)
    def count(self, event):
        counted.append(event.order_id)


# --8<-- [end:same_stream]

domain.init()
