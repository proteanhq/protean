"""Reduce Inventory stock when an Order ships, through an event and a command.

Usage:
    order = Order(order_id="ORD-001", product_id="PROD-100", quantity=5)
    order.ship()
    domain.repository_for(Order).add(order)
    # InventorySyncHandler issues ReduceStock, and Inventory's stock drops by 5
"""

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

domain = Domain()

# Sync processing runs the event and the command in this process. The order's unit
# of work delivers OrderShipped on commit. ``current_domain.process`` runs the
# ReduceStock handler immediately. A deployed domain keeps both settings asynchronous. The
# server then delivers the event and the command.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class OrderShipped(Event, part_of="Order"):
    """An order was shipped."""

    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


class ReduceStock(Command, part_of="Inventory"):
    """Reduce a product's stock for one shipped order."""

    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


class Order(Aggregate):
    """A customer's order for one product."""

    order_id: Identifier(identifier=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    status: String(default="pending")

    def ship(self):
        if self.status != "pending":
            raise ValueError(f"Cannot ship order in '{self.status}' status")
        self.status = "shipped"

        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                product_id=self.product_id,
                quantity=self.quantity,
            )
        )


class Inventory(Aggregate):
    """The stock level of one product."""

    product_id: Identifier(required=True)
    in_stock: Integer(required=True)
    applied_order_ids: List(content_type=String)

    def reduce_stock(self, order_id: str, quantity: int):
        if quantity > self.in_stock:
            raise ValueError(
                f"Insufficient stock: have {self.in_stock}, need {quantity}"
            )
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Handles the commands that change an Inventory."""

    @handle(ReduceStock)
    def reduce_stock(self, command: ReduceStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(product_id=command.product_id)
        if command.order_id in inventory.applied_order_ids:
            # Already applied. Events are delivered at least once, and a
            # redelivered OrderShipped reissues ReduceStock.
            return
        inventory.reduce_stock(command.order_id, command.quantity)
        repo.add(inventory)


class InventorySyncHandler(EventHandler, part_of=Order):
    """Issues ReduceStock to Inventory when an order ships."""

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        inventory = Inventory(product_id="PROD-100", in_stock=50)
        domain.repository_for(Inventory).add(inventory)

        order = Order(order_id="ORD-001", product_id="PROD-100", quantity=5)
        order.ship()
        domain.repository_for(Order).add(order)

        stock = domain.repository_for(Inventory).get(inventory.id)
        print(f"Stock level: {stock.in_stock}")  # Prints 45.
