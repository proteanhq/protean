import pytest

from myapp.domain import Inventory, InventoryCommandHandler, Order, ReserveStock, domain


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
