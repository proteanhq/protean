"""Unit-test an Order aggregate, its line items and its Money value object."""

from decimal import Decimal as D

from protean import Domain, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, HasMany, Identifier, Integer, String, ValueObject

domain = Domain()


@domain.value_object
class Money:
    """An amount of money in one currency."""

    amount: Decimal(precision=19, scale=4, required=True)
    currency: String(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)


@domain.event(part_of="Order")
class OrderPlaced:
    """An order was placed."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    item_count: Integer(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Order")
class OrderCancelled:
    """An order was cancelled."""

    order_id: Identifier(required=True)
    reason: String(required=True)


@domain.entity(part_of="Order")
class LineItem:
    """A product line in an order."""

    product_id: String(required=True, max_length=50)
    quantity: Integer(required=True, min_value=1)
    unit_price: ValueObject(Money, required=True)

    @property
    def subtotal(self) -> D:
        return self.quantity * self.unit_price.amount


@domain.aggregate
class Order:
    """A customer's request to buy products."""

    customer_id: String(required=True, max_length=50)
    status: String(default="draft")
    line_items = HasMany(LineItem)

    @invariant.post
    def must_have_items_when_placed(self):
        if self.status == "placed" and not self.line_items:
            raise ValidationError(
                {"_entity": ["Order must have at least one item to be placed"]}
            )

    @classmethod
    def create(cls, customer_id, items=None):
        order = cls(customer_id=customer_id)
        if items:
            order.add_line_items(items)
        return order

    def add_item(self, product_id, quantity, unit_price):
        item = LineItem(
            product_id=product_id,
            quantity=quantity,
            unit_price=Money(amount=unit_price),
        )
        self.add_line_items(item)
        return item

    def remove_item(self, product_id):
        item = next((i for i in self.line_items if i.product_id == product_id), None)
        if item is None:
            raise ValueError(f"No item with product_id '{product_id}'")
        self.remove_line_items(item)

    @property
    def total(self) -> D:
        if not self.line_items:
            return 0.0
        return sum(item.subtotal for item in self.line_items)

    def place(self):
        if self.status != "draft":
            raise ValueError(f"Cannot place order in '{self.status}' status")
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                item_count=len(self.line_items),
                total_amount=self.total,
            )
        )

    def cancel(self, reason):
        if self.status != "placed":
            raise ValueError(f"Cannot cancel order in '{self.status}' status")
        self.status = "cancelled"
        self.raise_(
            OrderCancelled(
                order_id=self.id,
                reason=reason,
            )
        )


# --- Tests ---

from decimal import Decimal as D

import pytest

from protean.exceptions import ValidationError


class TestOrderBehavior:
    def test_create_starts_as_a_draft(self):
        order = Order.create(customer_id="cust-1")
        assert order.customer_id == "cust-1"
        assert order.status == "draft"
        assert order._events == []

    def test_place_sets_status_to_placed(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=2, unit_price=D("10.00"))
        order.place()
        assert order.status == "placed"

    def test_add_and_remove_items(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=2, unit_price=D("10.00"))
        order.add_item(product_id="p-2", quantity=1, unit_price=D("25.00"))
        assert order.total == D("45.00")

        order.remove_item("p-1")
        assert [item.product_id for item in order.line_items] == ["p-2"]
        assert order.total == D("25.00")


class TestOrderEvents:
    def test_place_raises_order_placed_with_its_data(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=2, unit_price=D("10.00"))
        order.place()

        assert len(order._events) == 1
        event = order._events[0]
        assert isinstance(event, OrderPlaced)
        assert event.order_id == order.id
        assert event.customer_id == "cust-1"
        assert event.item_count == 1
        assert event.total_amount == D("20.00")

    def test_cancel_raises_order_cancelled(self):
        order = Order.create(customer_id="cust-1")
        order.add_item(product_id="p-1", quantity=1, unit_price=D("5.00"))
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
        order.add_item(product_id="p-1", quantity=1, unit_price=D("5.00"))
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
        assert result.amount == D("30.00")
        assert result.currency == "USD"

    def test_add_different_currency_fails(self):
        with pytest.raises(ValueError, match="Cannot add USD and EUR"):
            Money(amount=10.0).add(Money(amount=20.0, currency="EUR"))
