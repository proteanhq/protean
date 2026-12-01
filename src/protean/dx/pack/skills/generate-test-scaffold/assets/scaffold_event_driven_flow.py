"""Test an OrderPlaced event that reserves Inventory stock through a command."""

from protean import Domain, current_domain, handle
from protean.fields import Identifier, Integer, List, String

domain = Domain()


@domain.command(part_of="Inventory")
class ReserveStock:
    """Reserve stock for one placed order."""

    order_id: Identifier(required=True)
    product_id: String(required=True)
    quantity: Integer(required=True)


@domain.event(part_of="Order")
class OrderPlaced:
    """An order was placed."""

    order_id: Identifier(required=True)
    product_id: String(required=True)
    quantity: Integer(required=True)


@domain.event(part_of="Inventory")
class StockReserved:
    """Stock was reserved for an order."""

    inventory_id: Identifier(required=True)
    product_id: String(required=True)
    quantity_reserved: Integer(required=True)
    remaining_available: Integer(required=True)


@domain.aggregate
class Order:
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


@domain.aggregate
class Inventory:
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


@domain.command_handler(part_of=Inventory)
class InventoryCommandHandler:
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
@domain.event_handler(part_of=Order)
class InventoryReservationHandler:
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


# --- Tests ---

import pytest


class TestInventory:
    def test_reserve_moves_stock_to_reserved(self):
        inventory = Inventory(product_id="p-1", available=10)
        inventory.reserve("o-1", 4)

        assert inventory.available == 6
        assert inventory.reserved == 4
        assert inventory.applied_order_ids == ["o-1"]
        assert len(inventory._events) == 1
        assert inventory._events[0].remaining_available == 6

    def test_cannot_reserve_more_than_available(self):
        inventory = Inventory(product_id="p-1", available=3)
        with pytest.raises(ValueError, match="Insufficient stock"):
            inventory.reserve("o-1", 5)
        assert inventory.available == 3
        assert inventory.reserved == 0
        assert inventory.applied_order_ids == []


class TestReserveStockHandler:
    def test_a_repeated_command_reserves_once(self):
        # The test calls the handler directly and works in any processing mode.
        inventory = Inventory(product_id="p-1", available=100)
        domain.repository_for(Inventory).add(inventory)

        command = ReserveStock(order_id="o-1", product_id="p-1", quantity=5)
        InventoryCommandHandler().reserve_stock(command)
        InventoryCommandHandler().reserve_stock(command)

        updated = domain.repository_for(Inventory).get(inventory.id)
        assert updated.available == 95
        assert updated.reserved == 5
        assert updated.applied_order_ids == ["o-1"]


class TestCrossAggregateFlow:
    def test_order_placed_reserves_inventory(self):
        inventory = Inventory(product_id="p-1", available=100, reserved=0)
        domain.repository_for(Inventory).add(inventory)

        order = Order.place(customer_id="c-1", product_id="p-1", quantity=5)
        domain.repository_for(Order).add(order)

        updated = domain.repository_for(Inventory).get(inventory.id)
        assert updated.available == 95
        assert updated.reserved == 5
        assert updated.applied_order_ids == [order.id]

    def test_multiple_orders_accumulate_reservations(self):
        inventory = Inventory(product_id="p-1", available=100, reserved=0)
        domain.repository_for(Inventory).add(inventory)

        for quantity in (10, 15):
            order = Order.place(customer_id="c-1", product_id="p-1", quantity=quantity)
            domain.repository_for(Order).add(order)

        updated = domain.repository_for(Inventory).get(inventory.id)
        assert updated.available == 75
        assert updated.reserved == 25
