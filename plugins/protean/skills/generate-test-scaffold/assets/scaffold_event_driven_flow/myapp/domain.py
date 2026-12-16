"""An OrderPlaced event that reserves Inventory stock through a command."""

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


class ReserveStock(Command, part_of="Inventory"):
    """Reserve stock for one placed order."""

    order_id: Identifier(required=True)
    product_id: String(required=True)
    quantity: Integer(required=True)


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    order_id: Identifier(required=True)
    product_id: String(required=True)
    quantity: Integer(required=True)


class StockReserved(Event, part_of="Inventory"):
    """Stock was reserved for an order."""

    inventory_id: Identifier(required=True)
    product_id: String(required=True)
    quantity_reserved: Integer(required=True)
    remaining_available: Integer(required=True)


class Order(Aggregate):
    """A customer's request to buy a quantity of one product."""

    customer_id: String(required=True, max_length=50)
    product_id: String(required=True, max_length=50)
    quantity: Integer(required=True, min_value=1)
    status: String(default="draft")

    @classmethod
    def place(cls, customer_id, product_id, quantity):
        order = cls(
            customer_id=customer_id,
            product_id=product_id,
            quantity=quantity,
            status="placed",
        )
        order.raise_(
            OrderPlaced(
                order_id=order.id,
                product_id=order.product_id,
                quantity=order.quantity,
            )
        )
        return order


class Inventory(Aggregate):
    """The stock of one product.

    `applied_order_ids` holds the orders already applied. The command handler
    checks it, because the stock level does not record which orders were applied.
    """

    product_id: String(required=True, max_length=50)
    available: Integer(required=True, min_value=0)
    reserved: Integer(default=0)
    applied_order_ids: List(content_type=String)

    def reserve(self, order_id, quantity):
        """Reserve stock for one order.

        Raises:
            ValueError: The quantity is more than the available stock.
        """
        if quantity > self.available:
            raise ValueError(
                f"Insufficient stock: requested {quantity}, available {self.available}"
            )
        self.available -= quantity
        self.reserved += quantity
        self.applied_order_ids = [*self.applied_order_ids, order_id]
        self.raise_(
            StockReserved(
                inventory_id=self.id,
                product_id=self.product_id,
                quantity_reserved=quantity,
                remaining_available=self.available,
            )
        )


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Handles the commands that target an Inventory."""

    @handle(ReserveStock)
    def reserve_stock(self, command: ReserveStock):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.find_by(product_id=command.product_id)
        if command.order_id in inventory.applied_order_ids:
            # When OrderPlaced arrives twice, the event handler issues ReserveStock
            # twice with the same order_id. This check stops the second command
            # from taking the stock again.
            return
        inventory.reserve(command.order_id, command.quantity)
        repo.add(inventory)


# The handler is part of Order, because it reacts to Order's own event.
class InventoryReservationHandler(EventHandler, part_of=Order):
    """Issues ReserveStock to Inventory when an order is placed."""

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        current_domain.process(
            ReserveStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )
