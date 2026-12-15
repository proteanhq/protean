from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.fields import Identifier, Integer, List, String

domain = Domain(name="ecommerce")


# --8<-- [start:model]
class Order(Aggregate):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)

    def ship(self):
        self.raise_(
            OrderShipped(
                order_id=self.id,
                product_id=self.product_id,
                quantity=self.quantity,
            )
        )


class OrderShipped(Event, part_of=Order):
    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


class Inventory(Aggregate):
    product_id: Identifier(identifier=True)
    in_stock: Integer(required=True)
    applied_order_ids: List(content_type=String)

    def reduce_stock(self, order_id, quantity):
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class ReduceStock(Command, part_of=Inventory):
    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


# --8<-- [end:model]


# --8<-- [start:hand_off]
class OrderEventHandler(EventHandler, part_of=Order):
    """Asks Inventory to reduce stock when an order ships."""

    @handle(OrderShipped)
    def reduce_stock(self, event):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReduceStock)
    def reduce_stock(self, command):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)

        # Events arrive at least once. Skip an order already applied.
        if command.order_id in inventory.applied_order_ids:
            return

        inventory.reduce_stock(command.order_id, command.quantity)
        repo.add(inventory)


# --8<-- [end:hand_off]

domain.init()
