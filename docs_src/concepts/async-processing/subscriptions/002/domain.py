from protean import Aggregate, Domain, EventHandler, handle

domain = Domain(name="ecommerce")


# --8<-- [start:handler]
class Order(Aggregate): ...


class OrderEventHandler(EventHandler, part_of=Order):
    # Subscribes to Order's stream category ("ecommerce::order")
    ...


# --8<-- [end:handler]


# --8<-- [start:custom_category]
report: list[dict] = []


class OrderReportHandler(EventHandler, part_of=Order, stream_category="all_orders"):
    # Subscribes to "ecommerce::all_orders" instead of Order's default

    @handle("$any")
    def record(self, event):
        report.append(event.to_dict())


# --8<-- [end:custom_category]

domain.init()
