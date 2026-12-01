"""Reduce Inventory stock when an Order ships, through a command.

Usage:
    from cross_sync_order_inventory import Inventory, Order, ShipOrder, domain

    domain.init(traverse=False)
    with domain.domain_context():
        domain.repository_for(Inventory).add(
            Inventory(product_id="SKU-1", stock_level=10)
        )
        order = Order(product_id="SKU-1", quantity=3)
        domain.repository_for(Order).add(order)

        # Ships the order, which reduces the stock to 7.
        domain.process(ShipOrder(order_id=order.id))
"""

from protean import Domain, current_domain, handle
from protean.fields import Identifier, Integer, List, String

domain = Domain(__name__)

# Both run in-process, as in a test. OrderShipped reaches the event handler when the
# order's unit of work commits. ReduceStock reaches its handler as soon as it is issued.
# In a deployed domain both stay asynchronous. The server then runs the handlers.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.command(part_of="Order")
class ShipOrder:
    """A request to ship an order."""

    order_id: Identifier(required=True)


@domain.command(part_of="Inventory")
class ReduceStock:
    """A request to reduce a product's stock for one shipped order."""

    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


@domain.event(part_of="Order")
class OrderShipped:
    """Raised when an order is shipped."""

    order_id: Identifier(required=True)
    product_id: Identifier(required=True)
    quantity: Integer(required=True)


@domain.aggregate
class Order:
    """An order for a quantity of one product."""

    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    status: String(default="placed")

    def ship(self):
        self.status = "shipped"
        self.raise_(
            OrderShipped(
                order_id=self.id,
                product_id=self.product_id,
                quantity=self.quantity,
            )
        )


@domain.aggregate
class Inventory:
    """The stock of one product, with the ids of the orders already applied to it."""

    product_id: Identifier(required=True)
    stock_level: Integer(required=True)
    applied_order_ids: List(content_type=String)

    def reduce_stock(self, order_id, quantity):
        self.stock_level -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    """Handles the commands that change an Order."""

    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship()
        repo.add(order)


@domain.command_handler(part_of=Inventory)
class InventoryCommandHandler:
    """Handles the commands that change an Inventory."""

    @handle(ReduceStock)
    def reduce_stock(self, command: ReduceStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(product_id=command.product_id)
        if command.order_id in inventory.applied_order_ids:
            # Already applied. A redelivered OrderShipped reissues ReduceStock,
            # and reducing again would take the stock down twice.
            return
        inventory.reduce_stock(command.order_id, command.quantity)
        repo.add(inventory)


@domain.event_handler(part_of=Order)
class InventorySyncHandler:
    """Asks Inventory to reduce stock for each shipped order."""

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )
