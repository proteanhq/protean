from datetime import date, datetime
from enum import Enum

import pytest

from protean import Aggregate, Entity
from protean.core.aggregate import atomic_change
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import field


class OrderStatus(Enum):
    PENDING = "PENDING"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


class Order(Aggregate):
    customer_id: str | None = None
    order_date: date | None = None
    total_amount: float | None = None
    status: OrderStatus | None = None
    items: list["OrderItem"] = field(default_factory=list)

    @invariant.pre
    def order_date_must_be_in_the_past_and_status_pending_to_update_order(self):
        if (
            self.status != OrderStatus.PENDING
            or self.order_date >= datetime.today().date()
        ):
            raise ValidationError(
                {
                    "_entity": [
                        "Order date must be in the past and status PENDING to update order"
                    ]
                }
            )

    @invariant.post
    def total_amount_of_order_must_equal_sum_of_subtotal_of_all_items(self):
        if self.total_amount != sum(item.subtotal for item in self.items):
            raise ValidationError({"_entity": ["Total should be sum of item prices"]})

    @invariant.post
    def order_date_must_be_within_the_last_30_days_if_status_is_pending(self):
        if self.status == OrderStatus.PENDING and self.order_date < date(2020, 1, 1):
            raise ValidationError(
                {
                    "_entity": [
                        "Order date must be within the last 30 days if status is PENDING"
                    ]
                }
            )

    @invariant.post
    def customer_id_must_be_non_null_and_the_order_must_contain_at_least_one_item(self):
        if not self.customer_id or not self.items:
            raise ValidationError(
                {
                    "_entity": [
                        "Customer ID must be non-null and the order must contain at least one item"
                    ]
                }
            )

    def mark_shipped(self):
        self.status = OrderStatus.SHIPPED


class OrderItem(Entity, part_of=Order):
    product_id: str | None = None
    quantity: int | None = None
    price: float | None = None
    subtotal: float | None = None

    @invariant.post
    def the_quantity_must_be_a_positive_integer_and_the_subtotal_must_be_correctly_calculated(
        self,
    ):
        if self.quantity <= 0 or self.subtotal != self.quantity * self.price:
            raise ValidationError(
                {
                    "_entity": [
                        "Quantity must be a positive integer and the subtotal must be correctly calculated"
                    ]
                }
            )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItem)
    test_domain.init(traverse=False)


class TestEntityInvariantsOnInitialization:
    def test_with_valid_data(self):
        order = Order(
            customer_id="1",
            order_date="2020-01-01",
            total_amount=100.0,
            status="PENDING",
            items=[
                OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
                OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
            ],
        )
        assert order is not None

    def test_when_total_amount_is_not_sum_of_item_subtotals(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id="1",
                order_date="2020-01-01",
                total_amount=100.0,
                status="PENDING",
                items=[
                    OrderItem(product_id="1", quantity=2, price=10.0, subtotal=20.0),
                    OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
                ],
            )

        assert exc.value.messages["_entity"] == ["Total should be sum of item prices"]

    def test_when_order_date_is_not_within_the_last_30_days(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id="1",
                order_date="2019-12-01",
                total_amount=100.0,
                status="PENDING",
                items=[
                    OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
                    OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
                ],
            )

        assert exc.value.messages["_entity"] == [
            "Order date must be within the last 30 days if status is PENDING"
        ]

    def test_when_customer_ID_is_null(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id=None,
                order_date="2020-01-01",
                total_amount=100.0,
                status="PENDING",
                items=[
                    OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
                    OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
                ],
            )

        assert exc.value.messages["_entity"] == [
            "Customer ID must be non-null and the order must contain at least one item"
        ]

    def test_when_items_are_empty(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id="1",
                order_date="2020-01-01",
                total_amount=100.0,
                status="PENDING",
                items=[],
            )

        assert set(exc.value.messages["_entity"]) == {
            "Customer ID must be non-null and the order must contain at least one item",
            "Total should be sum of item prices",
        }

    def test_when_quantity_is_negative(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id="1",
                order_date="2020-01-01",
                total_amount=100.0,
                status="PENDING",
                items=[
                    OrderItem(product_id="1", quantity=-1, price=10.0, subtotal=10.0),
                    OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
                ],
            )

        # The aggregate's own total check fails in the same run.
        assert set(exc.value.messages["_entity"]) == {
            "Quantity must be a positive integer and the subtotal must be correctly calculated",
            "Total should be sum of item prices",
        }
        assert exc.value.location == "Order"

    def test_when_subtotal_is_incorrect(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id="1",
                order_date="2020-01-01",
                total_amount=100.0,
                status="PENDING",
                items=[
                    OrderItem(product_id="1", quantity=1, price=10.0, subtotal=20.0),
                    OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
                ],
            )

        # The aggregate's own total check fails in the same run.
        assert set(exc.value.messages["_entity"]) == {
            "Quantity must be a positive integer and the subtotal must be correctly calculated",
            "Total should be sum of item prices",
        }
        assert exc.value.location == "Order"


@pytest.fixture
def order():
    return Order(
        customer_id="1",
        order_date="2020-01-01",
        total_amount=100.0,
        status="PENDING",
        items=[
            OrderItem(product_id="1", quantity=4, price=10.0, subtotal=40.0),
            OrderItem(product_id="2", quantity=3, price=20.0, subtotal=60.0),
        ],
    )


class TestEntityInvariantsOnAttributeChanges:
    def test_when_total_amount_is_not_sum_of_item_subtotals(self, order):
        with pytest.raises(ValidationError) as exc:
            order.total_amount = 50.0

        assert exc.value.messages["_entity"] == ["Total should be sum of item prices"]

    def test_when_order_date_is_not_within_the_last_30_days(self, order):
        with pytest.raises(ValidationError) as exc:
            order.order_date = "2019-12-01"

        assert exc.value.messages["_entity"] == [
            "Order date must be within the last 30 days if status is PENDING"
        ]

    def test_when_customer_ID_is_null(self, order):
        with pytest.raises(ValidationError) as exc:
            order.customer_id = None

        assert exc.value.messages["_entity"] == [
            "Customer ID must be non-null and the order must contain at least one item"
        ]

    def test_when_items_are_empty(self, order):
        with pytest.raises(ValidationError) as exc:
            order.items = []

        assert set(exc.value.messages["_entity"]) == {
            "Customer ID must be non-null and the order must contain at least one item",
            "Total should be sum of item prices",
        }

    def test_when_invalid_item_is_added(self, order):
        with pytest.raises(ValidationError) as exc:
            order.items.append(
                OrderItem(product_id="3", quantity=2, price=10.0, subtotal=40.0)
            )

        # The aggregate's own total check fails in the same run.
        assert set(exc.value.messages["_entity"]) == {
            "Quantity must be a positive integer and the subtotal must be correctly calculated",
            "Total should be sum of item prices",
        }
        assert exc.value.location == "Order"

    def test_when_item_is_added_along_with_total_amount(self, order):
        try:
            with atomic_change(order):
                order.total_amount = 120.0
                order.items.append(
                    OrderItem(product_id="3", quantity=2, price=10.0, subtotal=20.0)
                )
        except ValidationError:
            pytest.fail("Failed to batch update attributes")

    def test_when_quantity_is_negative(self, order):
        with pytest.raises(ValidationError) as exc:
            order.items[0].quantity = -1

        assert exc.value.messages["_entity"] == [
            "Quantity must be a positive integer and the subtotal must be correctly calculated"
        ]

    def test_when_invalid_item_is_added_after_initialization(self, order):
        with pytest.raises(ValidationError) as exc:
            order.items.append(
                OrderItem(product_id="3", quantity=2, price=10.0, subtotal=40.0)
            )

        # The aggregate's own total check fails in the same run.
        assert set(exc.value.messages["_entity"]) == {
            "Quantity must be a positive integer and the subtotal must be correctly calculated",
            "Total should be sum of item prices",
        }
        assert exc.value.location == "Order"

    def test_when_item_price_is_changed_to_negative(self, order):
        with pytest.raises(ValidationError) as exc:
            order.items[0].price = -10.0

        assert exc.value.messages["_entity"] == [
            "Quantity must be a positive integer and the subtotal must be correctly calculated"
        ]


class TestEntityPreInvariantsChecks:
    def test_order_date_must_be_in_the_past_and_status_pending_to_update_order(
        self, order
    ):
        order.mark_shipped()
        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.items.append(
                OrderItem(product_id="3", quantity=2, price=10.0, subtotal=20.0)
            )
            order.total_amount = 120.0

        assert exc.value.messages["_entity"] == [
            "Order date must be in the past and status PENDING to update order"
        ]

    def test_triggering_pre_validation_with_attribute_change(self, order):
        # The test above runs the same check through atomic_change().
        order.mark_shipped()
        with pytest.raises(ValidationError) as exc:
            order.customer_id = "2"

        assert exc.value.messages["_entity"] == [
            "Order date must be in the past and status PENDING to update order"
        ]

    def test_add_items_triggers_pre_invariant_without_atomic_change(self, order):
        order.mark_shipped()
        with pytest.raises(ValidationError) as exc:
            order.items.append(
                OrderItem(product_id="3", quantity=2, price=10.0, subtotal=20.0)
            )

        assert exc.value.messages["_entity"] == [
            "Order date must be in the past and status PENDING to update order"
        ]

    def test_remove_items_triggers_pre_invariant(self, order):
        order.mark_shipped()
        with pytest.raises(ValidationError) as exc:
            order.items.remove(order.items[0])

        assert exc.value.messages["_entity"] == [
            "Order date must be in the past and status PENDING to update order"
        ]


class TestEntityPostInvariantsOnRemove:
    def test_remove_item_violating_post_invariant(self, order):
        # The total still counts the removed item.
        with pytest.raises(ValidationError) as exc:
            order.items.remove(order.items[0])

        assert exc.value.messages["_entity"] == ["Total should be sum of item prices"]

    def test_remove_item_with_atomic_change_and_total_update(self, order):
        item_to_remove = order.items[0]
        new_total = order.total_amount - item_to_remove.subtotal
        try:
            with atomic_change(order):
                order.items.remove(item_to_remove)
                order.total_amount = new_total
        except ValidationError:
            pytest.fail("Failed to remove item with atomic_change")
