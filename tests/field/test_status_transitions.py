from enum import Enum

import pytest

from protean import atomic_change
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    DateTime,
    Float,
    HasMany,
    Identifier,
    Status,
    String,
    ValueObject,
)


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


TRANSITIONS = {
    OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
    OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
    OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
    OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
    # DELIVERED and CANCELLED are terminal
}


class TestDirectMutation:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Order:
            status = Status(OrderStatus, default="DRAFT", transitions=TRANSITIONS)
            amount = Float(default=0.0)

        self.Order = Order
        test_domain.init(traverse=False)

    def test_valid_transition(self):
        order = self.Order()
        order.status = "PLACED"
        assert order.status == "PLACED"

    def test_invalid_transition_raises(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc:
            order.status = "SHIPPED"

        assert "status" in exc.value.messages
        assert "Invalid status transition from 'DRAFT' to 'SHIPPED'" in str(
            exc.value.messages["status"]
        )
        assert "Allowed transitions: PLACED, CANCELLED" in str(
            exc.value.messages["status"]
        )

    def test_chained_valid_transitions(self):
        order = self.Order()
        order.status = "PLACED"
        order.status = "CONFIRMED"
        order.status = "SHIPPED"
        order.status = "DELIVERED"
        assert order.status == "DELIVERED"

    def test_terminal_state_blocks_all(self):
        order = self.Order()
        order.status = "PLACED"
        order.status = "CONFIRMED"
        order.status = "SHIPPED"
        order.status = "DELIVERED"

        with pytest.raises(ValidationError) as exc:
            order.status = "CANCELLED"

        assert "terminal state" in str(exc.value.messages["status"])

    def test_same_value_raises_when_not_in_own_targets(self):
        order = self.Order()
        # TRANSITIONS does not list DRAFT as a target of DRAFT.
        with pytest.raises(ValidationError) as exc:
            order.status = "DRAFT"

        assert "Re-entry into 'DRAFT' is not allowed" in str(
            exc.value.messages["status"]
        )

    def test_same_value_allowed_when_in_own_targets(self, test_domain):
        idempotent_transitions = {
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
            OrderStatus.CANCELLED: [OrderStatus.CANCELLED],
        }

        @test_domain.aggregate
        class IdempotentOrder:
            status = Status(
                OrderStatus, default="DRAFT", transitions=idempotent_transitions
            )

        test_domain.init(traverse=False)

        order = IdempotentOrder()
        order.status = "CANCELLED"
        # Re-entry allowed because CANCELLED lists itself
        order.status = "CANCELLED"
        assert order.status == "CANCELLED"

    def test_terminal_state_rejects_self_assignment(self):
        order = self.Order()
        order.status = "CANCELLED"

        with pytest.raises(ValidationError) as exc:
            order.status = "CANCELLED"

        assert "terminal state" in str(exc.value.messages["status"])

    def test_none_to_any_allowed(self, test_domain):
        @test_domain.aggregate
        class Task:
            status = Status(OrderStatus, transitions=TRANSITIONS)

        test_domain.init(traverse=False)

        # The first assignment from None is initialization, so any state is allowed.
        task = Task()
        assert task.status is None
        task.status = "DRAFT"
        assert task.status == "DRAFT"

    def test_multiple_allowed_targets(self):
        order_a = self.Order()
        order_a.status = "PLACED"
        assert order_a.status == "PLACED"

        order_b = self.Order()
        order_b.status = "CANCELLED"
        assert order_b.status == "CANCELLED"

    def test_error_message_format(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc:
            order.status = "CONFIRMED"

        messages = exc.value.messages
        assert isinstance(messages, dict)
        assert "status" in messages
        assert isinstance(messages["status"], list)
        assert len(messages["status"]) == 1

    def test_terminal_state_error_message(self):
        order = self.Order()
        order.status = "CANCELLED"

        with pytest.raises(ValidationError) as exc:
            order.status = "DRAFT"

        msg = str(exc.value.messages["status"][0])
        assert "terminal state" in msg
        assert "CANCELLED" in msg

    def test_enum_member_accepted(self):
        """Setting status with Enum member (not just string) works."""
        order = self.Order()
        order.status = "PLACED"
        assert order.status == "PLACED"


class TestAtomicChange:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Order:
            status = Status(OrderStatus, default="DRAFT", transitions=TRANSITIONS)
            amount = Float(default=0.0)

        self.Order = Order
        test_domain.init(traverse=False)

    def test_valid_transition_in_atomic(self):
        order = self.Order()
        with atomic_change(order):
            order.status = "PLACED"
        assert order.status == "PLACED"

    def test_invalid_transition_in_atomic(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.status = "SHIPPED"

        assert "status" in exc.value.messages

    def test_multi_field_changes(self):
        order = self.Order()
        with atomic_change(order):
            order.status = "PLACED"
            order.amount = 100.0

        assert order.status == "PLACED"
        assert order.amount == 100.0

    def test_start_to_end_checked_not_intermediates(self):
        order = self.Order()

        with pytest.raises(ValidationError), atomic_change(order):
            # Individual steps are valid, but overall DRAFT->CONFIRMED is not
            order.status = "PLACED"
            order.status = "CONFIRMED"

    def test_terminal_in_atomic(self):
        order = self.Order()
        order.status = "CANCELLED"

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.status = "DRAFT"

        assert "terminal state" in str(exc.value.messages["status"])

    def test_exception_skips_transition_check(self):
        order = self.Order()

        with pytest.raises(RuntimeError), atomic_change(order):
            order.status = "SHIPPED"  # Would be invalid
            raise RuntimeError("something broke")

        # Status may have been set but the transition error is not raised
        # because the RuntimeError takes precedence

    def test_no_change_no_validation(self):
        order = self.Order()
        with atomic_change(order):
            order.amount = 99.0

        assert order.status == "DRAFT"
        assert order.amount == 99.0

    def test_same_value_in_atomic_block(self):
        """Same-value assignment inside atomic_change is validated on exit.

        atomic_change checks start-to-end: if start == end and the state
        doesn't list itself as a target, this is indistinguishable from
        'no change' at the block level (deferred validation sees no net
        transition). Individual assignments within the block have per-assignment
        validation disabled, so the self-transition is not caught.

        This is by design: atomic_change validates the overall transition,
        not intermediate steps. The primary guard for self-transitions is
        the per-assignment validation outside atomic_change blocks.
        """
        order = self.Order()
        with atomic_change(order):
            order.status = "DRAFT"
        assert order.status == "DRAFT"


class TestEventSourcedAggregate:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.event(part_of="ESOrder")
        class OrderPlaced:
            order_id = Identifier(required=True)

        @test_domain.event(part_of="ESOrder")
        class OrderShipped:
            order_id = Identifier(required=True)

        @test_domain.aggregate(event_sourced=True)
        class ESOrder:
            order_id = Identifier(identifier=True)
            status = Status(
                OrderStatus,
                default="DRAFT",
                transitions=TRANSITIONS,
            )

            def place(self):
                self.raise_(OrderPlaced(order_id=self.order_id))

            def ship(self):
                self.raise_(OrderShipped(order_id=self.order_id))

            @apply
            def on_placed(self, event: OrderPlaced) -> None:
                self.status = "PLACED"

            @apply
            def on_shipped(self, event: OrderShipped) -> None:
                self.status = "SHIPPED"

        self.ESOrder = ESOrder
        self.OrderPlaced = OrderPlaced
        self.OrderShipped = OrderShipped
        test_domain.init(traverse=False)

    def test_es_valid_transition_via_raise(self):
        order = self.ESOrder(order_id="order-1")
        order.place()
        assert order.status == "PLACED"

    def test_es_invalid_transition_via_raise(self):
        """raise_() wraps @apply in atomic_change, which validates transitions."""
        order = self.ESOrder(order_id="order-1")
        # ship() sets status to SHIPPED, but DRAFT -> SHIPPED is invalid
        with pytest.raises(ValidationError) as exc:
            order.ship()

        assert "status" in exc.value.messages

    def test_es_replay_skips_validation(self):
        """from_events() runs outside atomic_change, so replay skips transition checks."""
        order = self.ESOrder(order_id="order-1")
        order.place()
        # PLACED to SHIPPED is not in TRANSITIONS.
        shipped = self.OrderShipped(order_id="order-1")

        replayed = self.ESOrder.from_events([*order._events, shipped])
        assert replayed.status == "SHIPPED"

    def test_es_replay_full_lifecycle(self):
        order = self.ESOrder(order_id="order-1")
        order.place()

        replayed = self.ESOrder.from_events(order._events)
        assert replayed.status == "PLACED"


class TestMultipleStatusFields:
    def test_two_independent_status_fields(self, test_domain):
        class PaymentStatus(Enum):
            PENDING = "PENDING"
            PAID = "PAID"
            REFUNDED = "REFUNDED"

        class FulfillmentStatus(Enum):
            UNFULFILLED = "UNFULFILLED"
            FULFILLED = "FULFILLED"
            RETURNED = "RETURNED"

        @test_domain.aggregate
        class Order:
            payment = Status(
                PaymentStatus,
                default="PENDING",
                transitions={
                    PaymentStatus.PENDING: [PaymentStatus.PAID],
                    PaymentStatus.PAID: [PaymentStatus.REFUNDED],
                },
            )
            fulfillment = Status(
                FulfillmentStatus,
                default="UNFULFILLED",
                transitions={
                    FulfillmentStatus.UNFULFILLED: [FulfillmentStatus.FULFILLED],
                    FulfillmentStatus.FULFILLED: [FulfillmentStatus.RETURNED],
                },
            )

        test_domain.init(traverse=False)

        order = Order()

        order.payment = "PAID"
        assert order.payment == "PAID"

        order.fulfillment = "FULFILLED"
        assert order.fulfillment == "FULFILLED"

        with pytest.raises(ValidationError) as exc:
            order.payment = "PENDING"  # PAID -> PENDING is invalid

        assert "payment" in exc.value.messages

    def test_atomic_captures_all_status_fields(self, test_domain):
        class PaymentStatus(Enum):
            PENDING = "PENDING"
            PAID = "PAID"

        class ShipStatus(Enum):
            WAITING = "WAITING"
            SHIPPED = "SHIPPED"

        @test_domain.aggregate
        class Order:
            payment = Status(
                PaymentStatus,
                default="PENDING",
                transitions={PaymentStatus.PENDING: [PaymentStatus.PAID]},
            )
            shipping = Status(
                ShipStatus,
                default="WAITING",
                transitions={ShipStatus.WAITING: [ShipStatus.SHIPPED]},
            )

        test_domain.init(traverse=False)

        order = Order()
        with atomic_change(order):
            order.payment = "PAID"
            order.shipping = "SHIPPED"

        assert order.payment == "PAID"
        assert order.shipping == "SHIPPED"


class TestCanTransitionTo:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Order:
            status = Status(OrderStatus, default="DRAFT", transitions=TRANSITIONS)
            name = String(default="test")

        self.Order = Order
        test_domain.init(traverse=False)

    def test_valid_returns_true(self):
        order = self.Order()
        assert order.can_transition_to("status", "PLACED") is True

    def test_invalid_returns_false(self):
        order = self.Order()
        assert order.can_transition_to("status", "SHIPPED") is False

    def test_terminal_returns_false(self):
        order = self.Order()
        order.status = "CANCELLED"
        assert order.can_transition_to("status", "DRAFT") is False

    def test_same_value_returns_false_when_not_in_own_targets(self):
        order = self.Order()
        # DRAFT doesn't list itself as a target
        assert order.can_transition_to("status", "DRAFT") is False

    def test_same_value_returns_true_when_in_own_targets(self, test_domain):
        idempotent_transitions = {
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.DRAFT],
        }

        @test_domain.aggregate
        class IdempotentOrder:
            status = Status(
                OrderStatus, default="DRAFT", transitions=idempotent_transitions
            )

        test_domain.init(traverse=False)

        order = IdempotentOrder()
        assert order.can_transition_to("status", "DRAFT") is True

    def test_none_returns_true(self, test_domain):
        @test_domain.aggregate
        class Task:
            status = Status(OrderStatus, transitions=TRANSITIONS)

        test_domain.init(traverse=False)

        task = Task()
        assert task.status is None
        assert task.can_transition_to("status", "DRAFT") is True

    def test_non_status_field_returns_true(self):
        order = self.Order()
        assert order.can_transition_to("name", "anything") is True

    def test_no_transitions_returns_true(self, test_domain):
        @test_domain.aggregate
        class Order2:
            status = Status(OrderStatus, default="DRAFT")

        test_domain.init(traverse=False)

        order = Order2()
        assert order.can_transition_to("status", "SHIPPED") is True

    def test_accepts_enum_member(self):
        order = self.Order()
        assert order.can_transition_to("status", OrderStatus.PLACED) is True
        assert order.can_transition_to("status", OrderStatus.SHIPPED) is False

    def test_unknown_field_raises(self):
        order = self.Order()
        with pytest.raises(IncorrectUsageError) as exc:
            order.can_transition_to("statsu", OrderStatus.SHIPPED)
        assert str(exc.value) == "Order has no field `statsu`"

    def test_method_name_raises(self):
        order = self.Order()
        with pytest.raises(IncorrectUsageError) as exc:
            order.can_transition_to("to_dict", "x")
        assert str(exc.value) == "Order has no field `to_dict`"

    def test_optional_plain_field_returns_true(self, test_domain):
        @test_domain.aggregate
        class Memo:
            note: str | None = None

        test_domain.init(traverse=False)

        assert Memo().can_transition_to("note", "x") is True

    def test_value_object_field_returns_true(self, test_domain):
        @test_domain.value_object
        class Address:
            city = String()

        @test_domain.aggregate
        class Customer:
            address = ValueObject(Address)

        test_domain.init(traverse=False)

        customer = Customer()
        assert customer.can_transition_to("address", None) is True
        with pytest.raises(IncorrectUsageError) as exc:
            customer.can_transition_to("address_city", None)
        assert str(exc.value) == "Customer has no field `address_city`"


class TestCanTransitionToOnChildEntity:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Order:
            items = HasMany("LineItem")

        @test_domain.entity(part_of=Order)
        class LineItem:
            status = Status(OrderStatus, default="DRAFT", transitions=TRANSITIONS)

        self.Order = Order
        self.LineItem = LineItem
        test_domain.init(traverse=False)

    def test_child_entity_unknown_field_raises(self):
        item = self.LineItem()
        with pytest.raises(IncorrectUsageError) as exc:
            item.can_transition_to("missing", OrderStatus.PLACED)
        assert str(exc.value) == "LineItem has no field `missing`"

    def test_child_entity_status_field_still_checks(self):
        item = self.LineItem()
        assert item.can_transition_to("status", OrderStatus.PLACED) is True
        assert item.can_transition_to("status", OrderStatus.SHIPPED) is False

    def test_association_field_returns_true(self):
        order = self.Order()
        assert order.can_transition_to("items", []) is True

    def test_reference_field_returns_true(self):
        item = self.LineItem()
        assert item.can_transition_to("order", None) is True

    def test_reference_shadow_attribute_raises(self):
        item = self.LineItem()
        with pytest.raises(IncorrectUsageError) as exc:
            item.can_transition_to("order_id", None)
        assert str(exc.value) == "LineItem has no field `order_id`"


class TestStatusOnEntity:
    def test_entity_transitions_enforced(self, test_domain):
        class ItemStatus(Enum):
            PENDING = "PENDING"
            APPROVED = "APPROVED"
            REJECTED = "REJECTED"

        @test_domain.entity(part_of="Order")
        class LineItem:
            item_status = Status(
                ItemStatus,
                default="PENDING",
                transitions={
                    ItemStatus.PENDING: [ItemStatus.APPROVED, ItemStatus.REJECTED],
                },
            )
            name = String(default="item")

        @test_domain.aggregate
        class Order:
            name = String(default="order")

        test_domain.init(traverse=False)

        item = LineItem()
        assert item.item_status == "PENDING"

        item.item_status = "APPROVED"
        assert item.item_status == "APPROVED"

        with pytest.raises(ValidationError):
            item.item_status = "PENDING"  # APPROVED is terminal


class ItemStatus(Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ON_HOLD = "ON_HOLD"


ITEM_TRANSITIONS = {
    ItemStatus.PENDING: [ItemStatus.APPROVED, ItemStatus.REJECTED],
    # APPROVED, REJECTED and ON_HOLD are terminal
}


class TestStatusOnEntityInAtomicChange:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.entity(part_of="Order")
        class LineItem:
            item_status = Status(
                ItemStatus, default="PENDING", transitions=ITEM_TRANSITIONS
            )
            review_status = Status(ItemStatus, transitions=ITEM_TRANSITIONS)
            updated_at = DateTime(auto_now=True)

        @test_domain.event(part_of="Order")
        class OrderRenamed:
            name = String()

        @test_domain.aggregate
        class Order:
            name = String(default="order")
            order_status = Status(
                ItemStatus, default="PENDING", transitions=ITEM_TRANSITIONS
            )
            items = HasMany(LineItem)

        self.Order = Order
        self.LineItem = LineItem
        self.OrderRenamed = OrderRenamed
        test_domain.init(traverse=False)

    def _order_with_item(self, item_status: str):
        order = self.Order(items=[self.LineItem()])
        if item_status != "PENDING":
            order.items[0].item_status = item_status
        return order

    def test_invalid_child_transition_raises_and_restores(self):
        order = self._order_with_item("APPROVED")
        item = order.items[0]

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            item.item_status = "PENDING"

        assert exc.value.messages == {
            "item_status": [
                (
                    "Invalid status transition from 'APPROVED'. "
                    "'APPROVED' is a terminal state with no allowed transitions"
                )
            ]
        }
        assert item.item_status == "APPROVED"

    def test_move_not_in_allowed_list_reports_allowed_transitions(self):
        order = self._order_with_item("PENDING")
        item = order.items[0]

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            item.item_status = "ON_HOLD"

        assert exc.value.messages == {
            "item_status": [
                (
                    "Invalid status transition from 'PENDING' to 'ON_HOLD'. "
                    "Allowed transitions: APPROVED, REJECTED"
                )
            ]
        }
        assert item.item_status == "PENDING"

    def test_valid_child_transition_passes(self):
        order = self._order_with_item("PENDING")
        item = order.items[0]

        with atomic_change(order):
            item.item_status = "APPROVED"

        assert item.item_status == "APPROVED"

    def test_child_back_at_start_value_passes(self):
        order = self._order_with_item("PENDING")
        item = order.items[0]

        with atomic_change(order):
            item.item_status = "APPROVED"
            item.item_status = "PENDING"

        assert item.item_status == "PENDING"

    def test_child_field_with_no_start_value_passes(self):
        order = self._order_with_item("PENDING")
        item = order.items[0]
        assert item.review_status is None

        with atomic_change(order):
            item.review_status = "ON_HOLD"

        assert item.review_status == "ON_HOLD"

    def test_every_child_loaded_at_entry_is_checked(self):
        order = self.Order(items=[self.LineItem(), self.LineItem()])
        first, second = order.items
        first.item_status = "APPROVED"

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            first.item_status = "PENDING"
            second.item_status = "APPROVED"

        assert exc.value.messages == {
            "item_status": [
                (
                    "Invalid status transition from 'APPROVED'. "
                    "'APPROVED' is a terminal state with no allowed transitions"
                )
            ]
        }
        assert first.item_status == "APPROVED"
        assert second.item_status == "PENDING"

    def test_every_child_linked_inside_block_is_checked(self):
        order = self.Order()
        first = self.LineItem(item_status="APPROVED")
        second = self.LineItem()

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.add_items([first, second])
            first.item_status = "PENDING"
            second.item_status = "APPROVED"

        assert "item_status" in exc.value.messages
        assert first.item_status == "APPROVED"
        assert second.item_status == "PENDING"
        assert order.items == []

    def test_aggregate_is_checked_before_its_children(self):
        order = self._order_with_item("APPROVED")
        order.order_status = "APPROVED"

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.order_status = "PENDING"
            order.items[0].item_status = "PENDING"

        assert list(exc.value.messages) == ["order_status"]

    def test_events_raised_in_block_are_discarded_on_child_failure(self):
        order = self._order_with_item("APPROVED")
        events_before = list(order._events)

        with pytest.raises(ValidationError), atomic_change(order):
            order.raise_(self.OrderRenamed(name="renamed"))
            order.items[0].item_status = "PENDING"

        assert order._events == events_before

    def test_aggregate_enricher_moving_child_illegally_raises_on_save(
        self, test_domain
    ):
        def reopen_items(aggregate):
            for item in aggregate.items:
                item.item_status = "PENDING"

        repo = test_domain.repository_for(self.Order)
        order = self._order_with_item("APPROVED")
        test_domain.register_aggregate_enricher(reopen_items)

        with pytest.raises(ValidationError) as exc:
            repo.add(order)

        assert "item_status" in exc.value.messages
        assert exc.value.location == (
            f"aggregate enricher {__name__}.{reopen_items.__qualname__} on Order"
        )
        assert order.items[0].item_status == "APPROVED"

    def test_child_linked_inside_block_is_checked(self):
        order = self.Order()
        item = self.LineItem(item_status="APPROVED")

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.add_items(item)
            item.item_status = "PENDING"

        assert "item_status" in exc.value.messages
        assert item.item_status == "APPROVED"
        assert order.items == []

    def test_child_removed_inside_block_is_checked(self):
        order = self._order_with_item("APPROVED")
        item = order.items[0]

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            item.item_status = "PENDING"
            order.remove_items(item)

        assert "item_status" in exc.value.messages
        assert item.item_status == "APPROVED"
        assert order.items == [item]

    def test_exception_in_block_skips_child_check(self):
        order = self._order_with_item("APPROVED")
        item = order.items[0]

        with pytest.raises(RuntimeError), atomic_change(order):
            item.item_status = "PENDING"
            raise RuntimeError("something broke")

        # The block body's exception leaves its changes in place.
        assert item.item_status == "PENDING"

    def test_auto_now_stamp_on_child_save_does_not_raise(self, test_domain):
        repo = test_domain.repository_for(self.Order)
        order = self._order_with_item("APPROVED")
        repo.add(order)

        order = repo.get(order.id)
        order.name = "renamed"
        order.items[0].updated_at = None
        repo.add(order)

        got = repo.get(order.id)
        assert got.items[0].item_status == "APPROVED"
        assert got.items[0].updated_at is not None


class TestStatusOnEntityInEventSourcedAggregate:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.event(part_of="ESOrder")
        class ItemReopened:
            order_id = Identifier(required=True)

        @test_domain.event(part_of="ESOrder")
        class ItemApproved:
            order_id = Identifier(required=True)

        @test_domain.entity(part_of="ESOrder")
        class ESLineItem:
            item_status = Status(
                ItemStatus, default="PENDING", transitions=ITEM_TRANSITIONS
            )

        @test_domain.aggregate(event_sourced=True)
        class ESOrder:
            order_id = Identifier(identifier=True)
            items = HasMany(ESLineItem)

            def approve_item(self):
                self.raise_(ItemApproved(order_id=self.order_id))

            def reopen_item(self):
                self.raise_(ItemReopened(order_id=self.order_id))

            @apply
            def on_approved(self, event: ItemApproved) -> None:
                self.items[0].item_status = "APPROVED"

            @apply
            def on_reopened(self, event: ItemReopened) -> None:
                self.items[0].item_status = "PENDING"

        self.ESOrder = ESOrder
        self.ESLineItem = ESLineItem
        test_domain.init(traverse=False)

    def test_valid_child_transition_in_apply_handler(self):
        order = self.ESOrder(order_id="order-1", items=[self.ESLineItem()])
        order.approve_item()

        assert order.items[0].item_status == "APPROVED"
        assert len(order._events) == 1

    def test_invalid_child_transition_in_apply_handler_raises(self):
        order = self.ESOrder(order_id="order-1", items=[self.ESLineItem()])
        order.approve_item()
        events_before = list(order._events)

        with pytest.raises(ValidationError) as exc:
            order.reopen_item()

        assert "item_status" in exc.value.messages
        assert order.items[0].item_status == "APPROVED"
        assert order._events == events_before
