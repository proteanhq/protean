from decimal import Decimal

import pytest
from myapp.domain import Money, Order, OrderCancelled, OrderPlaced

from protean.exceptions import ValidationError


class TestOrderBehavior:
    def test_create_starts_as_a_draft(self):
        order = Order.create(customer_id="cust-1")
        assert order.customer_id == "cust-1"
        assert order.status == "draft"
        assert order._events == []

    def test_place_sets_status_to_placed(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=2, unit_price=Decimal("10.00"))
        order.place()
        assert order.status == "placed"

    def test_add_and_remove_items(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=2, unit_price=Decimal("10.00"))
        order.add_item(product_id="p-2", quantity=1, unit_price=Decimal("25.00"))
        assert order.total == Decimal("45.00")

        order.remove_item("p-1")
        assert [item.product_id for item in order.line_items] == ["p-2"]
        assert order.total == Decimal("25.00")


class TestOrderEvents:
    def test_place_raises_order_placed_with_its_data(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=2, unit_price=Decimal("10.00"))
        order.place()

        assert len(order._events) == 1
        event = order._events[0]
        assert isinstance(event, OrderPlaced)
        assert event.order_id == order.id
        assert event.customer_id == "cust-1"
        assert event.item_count == 1
        assert event.total_amount == Decimal("20.00")

    def test_cancel_raises_order_cancelled(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=1, unit_price=Decimal("5.00"))
        order.place()
        order._events.clear()  # Keep only the events cancel() raises

        order.cancel("changed my mind")

        assert order.status == "cancelled"
        assert len(order._events) == 1
        assert isinstance(order._events[0], OrderCancelled)
        assert order._events[0].reason == "changed my mind"


class TestOrderBusinessRules:
    def test_cannot_place_an_empty_order(self):
        order = Order.create(customer_id="cust-1")
        with pytest.raises(ValidationError) as exc_info:
            order.place()
        assert exc_info.value.messages == {
            "_entity": ["Order must have at least one item to be placed"]
        }

    def test_cannot_place_an_order_twice(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=1, unit_price=Decimal("5.00"))
        order.place()
        with pytest.raises(ValueError, match="Cannot place order in 'placed' status"):
            order.place()
        assert order.status == "placed"

    def test_cannot_cancel_a_draft_order(self):
        order = Order.create(customer_id="cust-1")
        with pytest.raises(ValueError, match="Cannot cancel order in 'draft' status"):
            order.cancel("too early")
        assert order.status == "draft"

    def test_cannot_remove_an_item_that_is_not_there(self):
        order = Order.create(customer_id="cust-1")
        with pytest.raises(ValueError, match="No item with product_id 'p-9'"):
            order.remove_item("p-9")


class TestMoney:
    def test_add_same_currency(self):
        result = Money(amount=10.0, currency="USD").add(Money(amount=20.0))
        assert result.amount == Decimal("30.00")
        assert result.currency == "USD"

    def test_add_different_currency_fails(self):
        with pytest.raises(ValueError, match="Cannot add USD and EUR"):
            Money(amount=10.0).add(Money(amount=20.0, currency="EUR"))
