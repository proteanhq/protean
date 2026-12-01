"""Change Inventory from Order's OrderShipped event through a ReduceStock command.

Usage:
    order = Order(book_id="BOOK-1", quantity=5, total_amount=50)
    domain.repository_for(Order).add(order)
    domain.process(ShipOrder(order_id=order.id))
    # ManageInventory reacts to OrderShipped and issues ReduceStock
"""

from protean import Domain, current_domain, handle
from protean.fields import Decimal, Identifier, Integer, List, String

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.command(part_of="Order")
class ShipOrder:
    """A request to ship an order."""

    order_id: Identifier(required=True)


@domain.command(part_of="Inventory")
class ReduceStock:
    """A request to reduce a book's stock for one shipped order."""

    order_id: Identifier(required=True)
    book_id: Identifier(required=True)
    quantity: Integer(required=True)


@domain.event(part_of="Order")
class OrderShipped:
    """Raised when an order is shipped."""

    order_id: Identifier(required=True)
    book_id: Identifier(required=True)
    quantity: Integer(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


@domain.aggregate
class Order:
    """An order for a quantity of one book."""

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


@domain.aggregate
class Inventory:
    """The stock of one book, with the ids of the orders already applied to it."""

    book_id: Identifier(required=True)
    in_stock: Integer(required=True)
    applied_order_ids: List(content_type=String)

    def reduce_stock(self, order_id, quantity):
        self.in_stock -= quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    """Handles the commands that change an Order."""

    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship_order()
        repo.add(order)


@domain.command_handler(part_of=Inventory)
class InventoryCommandHandler:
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


@domain.event_handler(part_of=Order)
class ManageInventory:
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


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        order = Order(book_id="BOOK-1", quantity=10, total_amount=100)
        domain.repository_for(Order).add(order)

        inventory = Inventory(book_id="BOOK-1", in_stock=100)
        domain.repository_for(Inventory).add(inventory)

        domain.process(ShipOrder(order_id=order.id))

        stock = domain.repository_for(Inventory).get(inventory.id)
        print(f"Stock level: {stock.in_stock}")
        assert stock.in_stock == 90
