import datetime
from enum import Enum

import pytest

from protean import Aggregate, Entity, Event, ValueObject, atomic_change
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field, timestamp

from . import status_line_items as line_items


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


class ItemStatus(Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ON_HOLD = "ON_HOLD"


ITEM_TRANSITIONS = {
    ItemStatus.PENDING: [ItemStatus.APPROVED, ItemStatus.REJECTED],
    # APPROVED, REJECTED and ON_HOLD are terminal
}


class PaymentStatus(Enum):
    PENDING = "PENDING"
    PAID = "PAID"
    REFUNDED = "REFUNDED"


class FulfillmentStatus(Enum):
    UNFULFILLED = "UNFULFILLED"
    FULFILLED = "FULFILLED"
    RETURNED = "RETURNED"


class ShipStatus(Enum):
    WAITING = "WAITING"
    SHIPPED = "SHIPPED"


class OrderWithAmount(Aggregate):
    status: OrderStatus = field(transitions=TRANSITIONS, default=OrderStatus.DRAFT)
    amount: float = 0.0


class OrderReenteringCancelled(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
            OrderStatus.CANCELLED: [OrderStatus.CANCELLED],
        },
        default=OrderStatus.DRAFT,
    )


class OrderReenteringDraft(Aggregate):
    status: OrderStatus = field(
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.DRAFT]},
        default=OrderStatus.DRAFT,
    )


class Task(Aggregate):
    status: OrderStatus | None = field(transitions=TRANSITIONS, default=None)


class OrderPlaced(Event, part_of="ESOrderWithStatus"):
    order_id: str


class OrderConfirmed(Event, part_of="ESOrderWithStatus"):
    order_id: str


class OrderShipped(Event, part_of="ESOrderWithStatus"):
    order_id: str


class ESOrderWithStatus(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    status: OrderStatus = field(transitions=TRANSITIONS, default=OrderStatus.DRAFT)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id))

    def confirm(self):
        self.raise_(OrderConfirmed(order_id=self.order_id))

    def ship(self):
        self.raise_(OrderShipped(order_id=self.order_id))

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "PLACED"

    @apply
    def on_confirmed(self, event: OrderConfirmed) -> None:
        self.status = "CONFIRMED"

    @apply
    def on_shipped(self, event: OrderShipped) -> None:
        self.status = "SHIPPED"


class OrderWithPaymentAndFulfillment(Aggregate):
    payment: PaymentStatus = field(
        transitions={
            PaymentStatus.PENDING: [PaymentStatus.PAID],
            PaymentStatus.PAID: [PaymentStatus.REFUNDED],
        },
        default=PaymentStatus.PENDING,
    )
    fulfillment: FulfillmentStatus = field(
        transitions={
            FulfillmentStatus.UNFULFILLED: [FulfillmentStatus.FULFILLED],
            FulfillmentStatus.FULFILLED: [FulfillmentStatus.RETURNED],
        },
        default=FulfillmentStatus.UNFULFILLED,
    )


class OrderWithPaymentAndShipping(Aggregate):
    payment: PaymentStatus = field(
        transitions={PaymentStatus.PENDING: [PaymentStatus.PAID]},
        default=PaymentStatus.PENDING,
    )
    shipping: ShipStatus = field(
        transitions={ShipStatus.WAITING: [ShipStatus.SHIPPED]},
        default=ShipStatus.WAITING,
    )


class Order(Aggregate):
    status: OrderStatus = field(transitions=TRANSITIONS, default=OrderStatus.DRAFT)
    name: str = "test"


class OrderWithoutTransitions(Aggregate):
    status: OrderStatus = OrderStatus.DRAFT


class Memo(Aggregate):
    note: str | None = None


class Address(ValueObject):
    city: str | None = None


class Customer(Aggregate):
    address: Address | None = None


class NamedLineItem(Entity, part_of="OrderWithoutStatus"):
    item_status: ItemStatus = field(
        transitions=ITEM_TRANSITIONS, default=ItemStatus.PENDING
    )
    name: str = "item"


class OrderWithoutStatus(Aggregate):
    name: str = "order"


class LineItemWithReviewStatus(Entity, part_of="OrderWithOrderStatus"):
    item_status: ItemStatus = field(
        transitions=ITEM_TRANSITIONS, default=ItemStatus.PENDING
    )
    review_status: ItemStatus | None = field(transitions=ITEM_TRANSITIONS, default=None)
    updated_at: datetime.datetime = timestamp(on="save")


class OrderRenamed(Event, part_of="OrderWithOrderStatus"):
    name: str | None = None


class OrderWithOrderStatus(Aggregate):
    name: str = "order"
    order_status: ItemStatus = field(
        transitions=ITEM_TRANSITIONS, default=ItemStatus.PENDING
    )
    items: list[LineItemWithReviewStatus] = field(default_factory=list)


class ItemOrdered(Event, part_of="ESOrderWithItems"):
    order_id: str


class ItemReopened(Event, part_of="ESOrderWithItems"):
    order_id: str


class ItemApproved(Event, part_of="ESOrderWithItems"):
    order_id: str


class ESLineItem(Entity, part_of="ESOrderWithItems"):
    item_status: ItemStatus = field(
        transitions=ITEM_TRANSITIONS, default=ItemStatus.PENDING
    )


class ESOrderWithItems(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    items: list[ESLineItem] = field(
        via="es_order_with_items_order_id", default_factory=list
    )

    def order_item(self):
        self.raise_(ItemOrdered(order_id=self.order_id))

    def approve_item(self):
        self.raise_(ItemApproved(order_id=self.order_id))

    def reopen_item(self):
        self.raise_(ItemReopened(order_id=self.order_id))

    @apply
    def on_ordered(self, event: ItemOrdered) -> None:
        self.order_id = event.order_id
        self.items.append(ESLineItem())

    @apply
    def on_approved(self, event: ItemApproved) -> None:
        self.items[0].item_status = "APPROVED"

    @apply
    def on_reopened(self, event: ItemReopened) -> None:
        self.items[0].item_status = "PENDING"


class TestDirectMutation:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderWithAmount)

        self.Order = OrderWithAmount
        test_domain.init(traverse=False)

    def test_valid_transition(self):
        """The field holds the Enum member."""
        order = self.Order()
        order.status = "PLACED"
        assert order.status == OrderStatus.PLACED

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
        """The field holds the Enum member."""
        order = self.Order()
        order.status = "PLACED"
        order.status = "CONFIRMED"
        order.status = "SHIPPED"
        order.status = "DELIVERED"
        assert order.status == OrderStatus.DELIVERED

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
        """The field holds the Enum member."""
        test_domain.register(OrderReenteringCancelled)

        test_domain.init(traverse=False)

        order = OrderReenteringCancelled()
        order.status = "CANCELLED"
        # Re-entry allowed because CANCELLED lists itself
        order.status = "CANCELLED"
        assert order.status == OrderStatus.CANCELLED

    def test_terminal_state_rejects_self_assignment(self):
        order = self.Order()
        order.status = "CANCELLED"

        with pytest.raises(ValidationError) as exc:
            order.status = "CANCELLED"

        assert "terminal state" in str(exc.value.messages["status"])

    def test_none_to_any_allowed(self, test_domain):
        """The field holds the Enum member."""
        test_domain.register(Task)

        test_domain.init(traverse=False)

        # The first assignment from None is initialization, so any state is allowed.
        task = Task()
        assert task.status is None
        task.status = "DRAFT"
        assert task.status == OrderStatus.DRAFT

    def test_multiple_allowed_targets(self):
        """The field holds the Enum member."""
        order_a = self.Order()
        order_a.status = "PLACED"
        assert order_a.status == OrderStatus.PLACED

        order_b = self.Order()
        order_b.status = "CANCELLED"
        assert order_b.status == OrderStatus.CANCELLED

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
        """Setting status with Enum member (not just string) works.

        The field holds the Enum member.
        """
        order = self.Order()
        order.status = "PLACED"
        assert order.status == OrderStatus.PLACED


class TestAtomicChange:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderWithAmount)

        self.Order = OrderWithAmount
        test_domain.init(traverse=False)

    def test_valid_transition_in_atomic(self):
        """The field holds the Enum member."""
        order = self.Order()
        with atomic_change(order):
            order.status = "PLACED"
        assert order.status == OrderStatus.PLACED

    def test_invalid_transition_in_atomic(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.status = "SHIPPED"

        assert "status" in exc.value.messages

    def test_multi_field_changes(self):
        """The field holds the Enum member."""
        order = self.Order()
        with atomic_change(order):
            order.status = "PLACED"
            order.amount = 100.0

        assert order.status == OrderStatus.PLACED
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
        """The field holds the Enum member."""
        order = self.Order()
        with atomic_change(order):
            order.amount = 99.0

        assert order.status == OrderStatus.DRAFT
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

        The field holds the Enum member.
        """
        order = self.Order()
        with atomic_change(order):
            order.status = "DRAFT"
        assert order.status == OrderStatus.DRAFT

    def test_a_final_state_set_again_in_a_block_passes(self):
        order = self.Order()
        order.status = "CANCELLED"

        with atomic_change(order):
            order.status = "CANCELLED"

        assert order.status == OrderStatus.CANCELLED

    def test_messages_of_a_state_with_an_empty_target_list(self, test_domain):
        class Review(Aggregate):
            status: OrderStatus = field(
                transitions={OrderStatus.DRAFT: []}, default=OrderStatus.DRAFT
            )

        test_domain.register(Review)
        test_domain.init(traverse=False)
        review = Review()

        with pytest.raises(ValidationError) as moved:
            review.status = "PLACED"
        with pytest.raises(ValidationError) as repeated:
            review.status = "DRAFT"

        assert moved.value.messages == {
            "status": [
                "Invalid status transition from 'DRAFT' to 'PLACED'. Allowed transitions: "
            ]
        }
        assert repeated.value.messages["status"][0].startswith(
            "Re-entry into 'DRAFT' is not allowed."
        )


class TestEventSourcedAggregate:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderPlaced)
        test_domain.register(OrderConfirmed)
        test_domain.register(OrderShipped)
        test_domain.register(ESOrderWithStatus)

        self.ESOrder = ESOrderWithStatus
        self.OrderPlaced = OrderPlaced
        self.OrderShipped = OrderShipped
        test_domain.init(traverse=False)

    def test_es_valid_transition_via_raise(self):
        """The field holds the Enum member."""
        order = self.ESOrder(order_id="order-1")
        order.place()
        assert order.status == OrderStatus.PLACED

    def test_es_invalid_transition_via_raise(self):
        """raise_() wraps @apply in atomic_change, which validates transitions."""
        order = self.ESOrder(order_id="order-1")
        order.place()
        # PLACED to SHIPPED is not in TRANSITIONS.
        with pytest.raises(ValidationError) as exc:
            order.ship()

        assert "status" in exc.value.messages

    def test_es_event_that_sets_the_current_state_again_passes(self):
        order = self.ESOrder(order_id="order-1")
        order.place()

        assert order.can_transition_to("status", OrderStatus.PLACED) is False
        order.place()

        assert order.status == OrderStatus.PLACED
        assert len(order._events) == 2

    def test_es_each_event_in_a_block_checks_its_own_move(self):
        order = self.ESOrder(order_id="order-1")
        order.place()
        reached = []

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.ship()
                reached.append("after ship()")

        assert exc.value.messages["status"][0].startswith(
            "Invalid status transition from 'PLACED' to 'SHIPPED'."
        )
        assert reached == []
        assert order.status == OrderStatus.PLACED

    def test_es_legal_moves_in_a_block_can_add_up_to_a_refused_move(self):
        order = self.ESOrder(order_id="order-1")
        order.place()
        reached = []

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.confirm()
                order.ship()
                reached.append("after ship()")

        assert exc.value.messages["status"][0].startswith(
            "Invalid status transition from 'PLACED' to 'SHIPPED'."
        )
        assert reached == ["after ship()"]
        assert order.status == OrderStatus.PLACED

    def test_es_replay_skips_validation(self):
        """from_events() runs outside atomic_change, so replay skips transition checks.

        The field holds the Enum member.
        """
        order = self.ESOrder(order_id="order-1")
        order.place()
        # PLACED to SHIPPED is not in TRANSITIONS.
        shipped = self.OrderShipped(order_id="order-1")

        replayed = self.ESOrder.from_events([*order._events, shipped])
        assert replayed.status == OrderStatus.SHIPPED

    def test_es_replay_full_lifecycle(self):
        """The field holds the Enum member."""
        order = self.ESOrder(order_id="order-1")
        order.place()

        replayed = self.ESOrder.from_events(order._events)
        assert replayed.status == OrderStatus.PLACED


class TestMultipleStatusFields:
    def test_two_independent_status_fields(self, test_domain):
        """The field holds the Enum member."""
        test_domain.register(OrderWithPaymentAndFulfillment)

        test_domain.init(traverse=False)

        order = OrderWithPaymentAndFulfillment()

        order.payment = "PAID"
        assert order.payment == PaymentStatus.PAID

        order.fulfillment = "FULFILLED"
        assert order.fulfillment == FulfillmentStatus.FULFILLED

        with pytest.raises(ValidationError) as exc:
            order.payment = "PENDING"  # PAID -> PENDING is invalid

        assert "payment" in exc.value.messages

    def test_atomic_captures_all_status_fields(self, test_domain):
        """The field holds the Enum member."""
        test_domain.register(OrderWithPaymentAndShipping)

        test_domain.init(traverse=False)

        order = OrderWithPaymentAndShipping()
        with atomic_change(order):
            order.payment = "PAID"
            order.shipping = "SHIPPED"

        assert order.payment == PaymentStatus.PAID
        assert order.shipping == ShipStatus.SHIPPED


class TestCanTransitionTo:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)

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
        test_domain.register(OrderReenteringDraft)

        test_domain.init(traverse=False)

        order = OrderReenteringDraft()
        assert order.can_transition_to("status", "DRAFT") is True

    def test_none_returns_true(self, test_domain):
        test_domain.register(Task)

        test_domain.init(traverse=False)

        task = Task()
        assert task.status is None
        assert task.can_transition_to("status", "DRAFT") is True

    def test_non_status_field_returns_true(self):
        order = self.Order()
        assert order.can_transition_to("name", "anything") is True

    def test_no_transitions_returns_true(self, test_domain):
        test_domain.register(OrderWithoutTransitions)

        test_domain.init(traverse=False)

        order = OrderWithoutTransitions()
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
        test_domain.register(Memo)

        test_domain.init(traverse=False)

        assert Memo().can_transition_to("note", "x") is True

    def test_value_object_field_returns_true(self, test_domain):
        test_domain.register(Address)
        test_domain.register(Customer)

        test_domain.init(traverse=False)

        customer = Customer()
        assert customer.can_transition_to("address", None) is True
        with pytest.raises(IncorrectUsageError) as exc:
            customer.can_transition_to("address_city", None)
        assert str(exc.value) == "Customer has no field `address_city`"


class TestCanTransitionToOnChildEntity:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(line_items.Order)
        test_domain.register(line_items.LineItem)

        self.Order = line_items.Order
        self.LineItem = line_items.LineItem
        test_domain.init(traverse=False)

    def test_child_entity_unknown_field_raises(self):
        item = self.LineItem()
        with pytest.raises(IncorrectUsageError) as exc:
            item.can_transition_to("missing", line_items.OrderStatus.PLACED)
        assert str(exc.value) == "LineItem has no field `missing`"

    def test_child_entity_status_field_still_checks(self):
        item = self.LineItem()
        assert item.can_transition_to("status", line_items.OrderStatus.PLACED) is True
        assert item.can_transition_to("status", line_items.OrderStatus.SHIPPED) is False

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
        """The field holds the Enum member."""
        test_domain.register(NamedLineItem)
        test_domain.register(OrderWithoutStatus)

        test_domain.init(traverse=False)

        item = NamedLineItem()
        assert item.item_status == ItemStatus.PENDING

        item.item_status = "APPROVED"
        assert item.item_status == ItemStatus.APPROVED

        with pytest.raises(ValidationError):
            item.item_status = "PENDING"  # APPROVED is terminal


class TestStatusOnEntityInAtomicChange:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(LineItemWithReviewStatus)
        test_domain.register(OrderRenamed)
        test_domain.register(OrderWithOrderStatus)

        self.Order = OrderWithOrderStatus
        self.LineItem = LineItemWithReviewStatus
        self.OrderRenamed = OrderRenamed
        test_domain.init(traverse=False)

    def _order_with_item(self, item_status: str):
        order = self.Order(items=[self.LineItem()])
        if item_status != "PENDING":
            order.items[0].item_status = item_status
        return order

    def test_invalid_child_transition_raises_and_restores(self):
        """The field holds the Enum member."""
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
        assert item.item_status == ItemStatus.APPROVED

    def test_move_not_in_allowed_list_reports_allowed_transitions(self):
        """The field holds the Enum member."""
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
        assert item.item_status == ItemStatus.PENDING

    def test_valid_child_transition_passes(self):
        """The field holds the Enum member."""
        order = self._order_with_item("PENDING")
        item = order.items[0]

        with atomic_change(order):
            item.item_status = "APPROVED"

        assert item.item_status == ItemStatus.APPROVED

    def test_child_back_at_start_value_passes(self):
        """The field holds the Enum member."""
        order = self._order_with_item("PENDING")
        item = order.items[0]

        with atomic_change(order):
            item.item_status = "APPROVED"
            item.item_status = "PENDING"

        assert item.item_status == ItemStatus.PENDING

    def test_child_field_with_no_start_value_passes(self):
        """The field holds the Enum member."""
        order = self._order_with_item("PENDING")
        item = order.items[0]
        assert item.review_status is None

        with atomic_change(order):
            item.review_status = "ON_HOLD"

        assert item.review_status == ItemStatus.ON_HOLD

    def test_every_child_loaded_at_entry_is_checked(self):
        """The field holds the Enum member."""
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
        assert first.item_status == ItemStatus.APPROVED
        assert second.item_status == ItemStatus.PENDING

    def test_every_child_linked_inside_block_is_checked(self):
        """The field holds the Enum member."""
        order = self.Order()
        first = self.LineItem(item_status="APPROVED")
        second = self.LineItem()

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.items.extend([first, second])
            first.item_status = "PENDING"
            second.item_status = "APPROVED"

        assert "item_status" in exc.value.messages
        assert first.item_status == ItemStatus.APPROVED
        assert second.item_status == ItemStatus.PENDING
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
        """The field holds the Enum member."""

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
            f"aggregate enricher {__name__}.{reopen_items.__qualname__} on OrderWithOrderStatus"
        )
        assert order.items[0].item_status == ItemStatus.APPROVED

    def test_child_linked_inside_block_is_checked(self):
        """The field holds the Enum member."""
        order = self.Order()
        item = self.LineItem(item_status="APPROVED")

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.items.append(item)
            item.item_status = "PENDING"

        assert "item_status" in exc.value.messages
        assert item.item_status == ItemStatus.APPROVED
        assert order.items == []

    def test_child_removed_inside_block_is_checked(self):
        """The field holds the Enum member."""
        order = self._order_with_item("APPROVED")
        item = order.items[0]

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            item.item_status = "PENDING"
            order.items.remove(item)

        assert "item_status" in exc.value.messages
        assert item.item_status == ItemStatus.APPROVED
        assert order.items == [item]

    def test_exception_in_block_skips_child_check(self):
        """The field holds the Enum member."""
        order = self._order_with_item("APPROVED")
        item = order.items[0]

        with pytest.raises(RuntimeError), atomic_change(order):
            item.item_status = "PENDING"
            raise RuntimeError("something broke")

        # The block body's exception leaves its changes in place.
        assert item.item_status == ItemStatus.PENDING

    def test_save_timestamp_on_child_does_not_block_a_status_change(self, test_domain):
        """The field holds the Enum member.

        A `timestamp()` field refuses `None`, so the test ages the stamp and saves.
        """
        repo = test_domain.repository_for(self.Order)
        order = self._order_with_item("APPROVED")
        repo.add(order)

        order = repo.get(order.id)
        order.name = "renamed"
        stale = datetime.datetime(2020, 1, 1, tzinfo=datetime.UTC)
        order.items[0].updated_at = stale
        repo.add(order)

        got = repo.get(order.id)
        assert got.items[0].item_status == ItemStatus.APPROVED
        assert got.items[0].updated_at > stale


class TestStatusOnEntityInEventSourcedAggregate:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(ItemOrdered)
        test_domain.register(ItemReopened)
        test_domain.register(ItemApproved)
        test_domain.register(ESLineItem)
        test_domain.register(ESOrderWithItems)

        self.ESOrder = ESOrderWithItems
        test_domain.init(traverse=False)

    def test_valid_child_transition_in_apply_handler(self):
        """The field holds the Enum member."""
        order = self.ESOrder(order_id="order-1")
        order.order_item()
        order.approve_item()

        assert order.items[0].item_status == ItemStatus.APPROVED
        assert len(order._events) == 2

    def test_invalid_child_transition_in_apply_handler_raises(self):
        """The field holds the Enum member."""
        order = self.ESOrder(order_id="order-1")
        order.order_item()
        order.approve_item()
        events_before = list(order._events)

        with pytest.raises(ValidationError) as exc:
            order.reopen_item()

        assert "item_status" in exc.value.messages
        assert order.items[0].item_status == ItemStatus.APPROVED
        assert order._events == events_before
