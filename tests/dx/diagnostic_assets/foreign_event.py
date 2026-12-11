from protean import Domain, handle
from protean.fields import Identifier, String

domain = Domain(name="Foreign")


@domain.aggregate
class Order:
    name = String()


@domain.event(part_of=Order)
class OrderPlaced:
    order_id = Identifier()


@domain.aggregate
class Inventory:
    sku = String()


@domain.event_handler(part_of=Inventory)
class InventoryHandler:
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass
