from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import field

domain = Domain(name="Foreign")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class Inventory(Aggregate):
    sku: str | None = field(max_length=50, default=None)


class InventoryHandler(EventHandler, part_of=Inventory):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass
