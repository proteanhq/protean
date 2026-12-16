from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import Identifier, String

domain = Domain(name="Foreign")


class Order(Aggregate):
    name = String()


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier()


class Inventory(Aggregate):
    sku = String()


class InventoryHandler(EventHandler, part_of=Inventory):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass
