"""Change Inventory from Order's OrderShipped event through a ReduceStock command.

Usage:
    order = Order(book_id="BOOK-1", quantity=5, total_amount=50)
    domain.repository_for(Order).add(order)
    domain.process(ShipOrder(order_id=order.id))
    # ManageInventory reacts to OrderShipped and issues ReduceStock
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
from protean.fields import Decimal, Identifier, Integer, List, String

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class ShipOrder(Command, part_of="Order"):
    """A request to ship an order."""

    order_id: Identifier(required=True)


class ReduceStock(Command, part_of="Inventory"):
    """A request to reduce a book's stock for one shipped order."""

    order_id: Identifier(required=True)
    book_id: Identifier(required=True)
    quantity: Integer(required=True)


class OrderShipped(Event, part_of="Order"):
    """Raised when an order is shipped."""

    order_id: Identifier(required=True)
    book_id: Identifier(required=True)
    quantity: Integer(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


class Order(Aggregate):
    """A customer's order for one book."""

    book_id: Identifier(required=True)
    quantity: Integer(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)
    status: String(choices=["PENDING", "SHIPPED", "DELIVERED"], default="PENDING")

    def ship_order(self):
        self.status = "SHIPPED"
        self.raise_(
            OrderShipped(
                order_id=self.id,
                book_id=self.book_id,
                quantity=self.quantity,
                total_amount=self.total_amount,
            )
        )


class Inventory(Aggregate):
    """The stock of one book."""

    book_id: Identifier(required=True)
    in_stock: Integer(required=True)
    applied_order_ids: List(content_type=String)

    def reduce_stock(self, order_id, quantity):
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


class OrderCommandHandler(CommandHandler, part_of=Order):
    """Handles the commands that change an Order."""

    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship_order()
        repo.add(order)


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Handles the commands that change an Inventory."""

    @handle(ReduceStock)
    def reduce_stock(self, command: ReduceStock):
        # The book id is not Inventory's identity, so `get` cannot load the inventory.
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(book_id=command.book_id)
        if command.order_id in inventory.applied_order_ids:
            # Already applied. A redelivered OrderShipped reissues ReduceStock,
            # and reducing again would take the stock down twice.
            return
        inventory.reduce_stock(command.order_id, command.quantity)
        repo.add(inventory)


class ManageInventory(EventHandler, part_of=Order):
    """Asks Inventory to reduce stock for each shipped order."""

    @handle(OrderShipped)
    def reduce_stock_level(self, event: OrderShipped):
        current_domain.process(
            ReduceStock(
                order_id=event.order_id,
                book_id=event.book_id,
                quantity=event.quantity,
            )
        )


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(book_id="BOOK-1", quantity=10, total_amount=100)
        domain.repository_for(Order).add(order)

        inventory = Inventory(book_id="BOOK-1", in_stock=100)
        domain.repository_for(Inventory).add(inventory)

        domain.process(ShipOrder(order_id=order.id))

        stock = domain.repository_for(Inventory).get(inventory.id)
        print(f"Stock level: {stock.in_stock}")
        assert stock.in_stock == 90
