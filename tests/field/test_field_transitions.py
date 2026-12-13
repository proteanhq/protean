"""A transition map declared with ``field(transitions=...)`` on an Enum field."""

from enum import Enum

import pytest

from protean import atomic_change
from protean.core.aggregate import BaseAggregate, apply
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import HasMany, Identifier, Status, String, field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"


class PaymentStatus(Enum):
    PAID = "PAID"
    PLACED = "PLACED"


class Level(Enum):
    LOW = 1
    MID = 2
    HIGH = 3


class Stage(Enum):
    INITIAL = None
    STARTED = "STARTED"


TRANSITIONS = {
    OrderStatus.DRAFT: [OrderStatus.PLACED],
    OrderStatus.PLACED: [OrderStatus.CONFIRMED],
}


def _messages(exc_info: pytest.ExceptionInfo[ValidationError], key: str) -> str:
    assert key in exc_info.value.messages
    return " ".join(exc_info.value.messages[key])


class TestDirectAssignment:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Order:
            status: OrderStatus = field(
                default=OrderStatus.DRAFT, transitions=TRANSITIONS
            )

        self.Order = Order
        test_domain.init(traverse=False)

    def test_allowed_move_succeeds(self):
        order = self.Order()
        order.status = OrderStatus.PLACED
        assert order.status in (OrderStatus.PLACED, "PLACED")

    def test_forbidden_move_names_current_state_and_targets(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.CONFIRMED

        message = _messages(exc, "status")
        assert "Invalid status transition from 'DRAFT' to 'CONFIRMED'" in message
        assert "Allowed transitions: PLACED" in message

    def test_key_absent_from_the_map_is_terminal(self):
        order = self.Order()
        order.status = OrderStatus.PLACED
        order.status = OrderStatus.CONFIRMED
        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.SHIPPED

        assert "'CONFIRMED' is a terminal state" in _messages(exc, "status")

    def test_same_value_move_not_in_own_targets_raises(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.DRAFT

        assert "Re-entry into 'DRAFT' is not allowed" in _messages(exc, "status")

    def test_same_value_move_in_own_targets_succeeds(self, test_domain):
        @test_domain.aggregate
        class Reentrant:
            status: OrderStatus = field(
                default=OrderStatus.DRAFT,
                transitions={OrderStatus.DRAFT: [OrderStatus.DRAFT]},
            )

        test_domain.init(traverse=False)

        order = Reentrant()
        order.status = OrderStatus.DRAFT
        assert order.status in (OrderStatus.DRAFT, "DRAFT")


class TestAtomicChange:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Order:
            status: OrderStatus = field(
                default=OrderStatus.DRAFT, transitions=TRANSITIONS
            )

        self.Order = Order
        test_domain.init(traverse=False)

    def test_forbidden_exit_raises(self):
        order = self.Order()
        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.status = OrderStatus.CONFIRMED

        assert "from 'DRAFT' to 'CONFIRMED'" in _messages(exc, "status")

    def test_allowed_exit_succeeds(self):
        order = self.Order()
        with atomic_change(order):
            order.status = OrderStatus.PLACED
            order.status = OrderStatus.CONFIRMED
            order.status = OrderStatus.PLACED

        assert order.status in (OrderStatus.PLACED, "PLACED")


class TestEmptyMap:
    def test_every_move_from_a_value_raises(self, test_domain):
        @test_domain.aggregate
        class Order:
            status: OrderStatus = field(default=OrderStatus.DRAFT, transitions={})

        test_domain.init(traverse=False)

        order = Order()
        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.PLACED
        assert "'DRAFT' is a terminal state" in _messages(exc, "status")

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.status = OrderStatus.CONFIRMED
        assert "'DRAFT' is a terminal state" in _messages(exc, "status")

    def test_optional_field_takes_one_first_state(self, test_domain):
        @test_domain.aggregate
        class Order:
            status: OrderStatus | None = field(transitions={})

        test_domain.init(traverse=False)

        order = Order(status=None)
        order.status = OrderStatus.PLACED
        assert order.status in (OrderStatus.PLACED, "PLACED")

        with pytest.raises(ValidationError) as exc:
            order.status = OrderStatus.CONFIRMED
        assert "'PLACED' is a terminal state" in _messages(exc, "status")

    def test_status_with_empty_map_refuses_a_change(self, test_domain):
        @test_domain.aggregate
        class Order:
            status = Status(OrderStatus, default="DRAFT", transitions={})

        test_domain.init(traverse=False)

        order = Order()
        with pytest.raises(ValidationError) as exc:
            order.status = "CONFIRMED"
        assert "'DRAFT' is a terminal state" in _messages(exc, "status")


class TestMemberWithNoneValue:
    """A member whose value is ``None`` is a set state, unlike a field with no value."""

    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Job:
            stage: Stage = field(default=Stage.INITIAL, transitions={})

        self.Job = Job
        test_domain.init(traverse=False)

    def test_direct_move_out_of_a_terminal_state_raises(self):
        job = self.Job()
        with pytest.raises(ValidationError) as exc:
            job.stage = Stage.STARTED
        assert "'None' is a terminal state" in _messages(exc, "stage")

    def test_atomic_move_out_of_a_terminal_state_raises(self):
        job = self.Job()
        with pytest.raises(ValidationError) as exc:
            with atomic_change(job):
                job.stage = Stage.STARTED
        assert "'None' is a terminal state" in _messages(exc, "stage")

    def test_can_transition_to_refuses_the_move(self):
        assert self.Job().can_transition_to("stage", Stage.STARTED) is False


class TestOptionalField:
    def test_first_move_from_none_succeeds(self, test_domain):
        @test_domain.aggregate
        class Order:
            status: OrderStatus | None = field(
                transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}
            )

        test_domain.init(traverse=False)

        order = Order(status=None)
        order.status = OrderStatus.PLACED
        assert order.status in (OrderStatus.PLACED, "PLACED")


class TestIntEnum:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class Gauge:
            level: Level = field(
                default=Level.LOW, transitions={Level.LOW: [Level.MID]}
            )

        self.Gauge = Gauge
        test_domain.init(traverse=False)

    def test_forbidden_direct_move_raises_validation_error(self):
        gauge = self.Gauge()
        with pytest.raises(ValidationError) as exc:
            gauge.level = Level.HIGH

        assert "Allowed transitions: 2" in _messages(exc, "level")

    def test_forbidden_atomic_move_raises_validation_error(self):
        gauge = self.Gauge()
        with pytest.raises(ValidationError) as exc:
            with atomic_change(gauge):
                gauge.level = Level.HIGH

        assert "Allowed transitions: 2" in _messages(exc, "level")


class TestChildEntity:
    def test_forbidden_move_raises_with_the_field_key(self, test_domain):
        class ItemStatus(Enum):
            PENDING = "PENDING"
            APPROVED = "APPROVED"
            REJECTED = "REJECTED"

        @test_domain.entity(part_of="Order")
        class LineItem:
            item_status: ItemStatus = field(
                default=ItemStatus.PENDING,
                transitions={ItemStatus.PENDING: [ItemStatus.APPROVED]},
            )

        @test_domain.aggregate
        class Order:
            items = HasMany("LineItem")

        test_domain.init(traverse=False)

        order = Order(items=[LineItem()])
        item = order.items[0]
        with pytest.raises(ValidationError) as exc:
            item.item_status = ItemStatus.REJECTED

        assert "from 'PENDING' to 'REJECTED'" in _messages(exc, "item_status")


class TestEventSourcedReplay:
    def test_replay_skips_the_check(self, test_domain):
        @test_domain.event(part_of="ESOrder")
        class OrderPlaced:
            order_id = Identifier(required=True)

        @test_domain.aggregate(event_sourced=True)
        class ESOrder:
            order_id = Identifier(identifier=True)
            status: OrderStatus = field(
                default=OrderStatus.DRAFT, transitions=TRANSITIONS
            )

            def place(self) -> None:
                self.raise_(OrderPlaced(order_id=self.order_id))

            @apply
            def on_placed(self, event: OrderPlaced) -> None:
                self.status = OrderStatus.PLACED

        test_domain.init(traverse=False)

        order = ESOrder(order_id="order-1")
        order.place()
        # A direct assignment that re-enters ``PLACED`` raises, so the replay
        # of a second ``OrderPlaced`` passes only when replay skips the check.
        with pytest.raises(ValidationError):
            order.status = OrderStatus.PLACED

        replayed = ESOrder.from_events([order._events[0], order._events[0]])
        assert replayed.status in (OrderStatus.PLACED, "PLACED")


class TestCanTransitionTo:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        @test_domain.aggregate
        class TypedOrder:
            status: OrderStatus = field(
                default=OrderStatus.DRAFT, transitions=TRANSITIONS
            )

        @test_domain.aggregate
        class StatusOrder:
            status = Status(OrderStatus, default="DRAFT", transitions=TRANSITIONS)

        @test_domain.aggregate
        class TypedTerminal:
            status: OrderStatus = field(default=OrderStatus.DRAFT, transitions={})

        @test_domain.aggregate
        class StatusTerminal:
            status = Status(OrderStatus, default="DRAFT", transitions={})

        self.pairs = [(TypedOrder, StatusOrder), (TypedTerminal, StatusTerminal)]
        test_domain.init(traverse=False)

    def test_both_forms_give_the_same_answers(self):
        answers = []
        for typed_cls, status_cls in self.pairs:
            for target in OrderStatus:
                typed = typed_cls().can_transition_to("status", target)
                status = status_cls().can_transition_to("status", target)
                answers.append((typed_cls.__name__, target, typed))
                assert typed == status

        assert answers
        allowed = {(name, target) for name, target, ok in answers if ok}
        assert allowed == {("TypedOrder", OrderStatus.PLACED)}


class TestFieldFormChecksAtClassCreation:
    def test_map_on_a_str_annotation_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: str = field(transitions={"DRAFT": ["PLACED"]})

        assert "Field `status` of `Order` declares `transitions`" in str(exc.value)
        assert "annotation is `str`" in str(exc.value)

    def test_map_on_a_string_field_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = String(transitions={"DRAFT": ["PLACED"]})

        assert "Field `status` of `Order` declares `transitions` and has no Enum" in (
            str(exc.value)
        )

    def test_map_on_a_union_of_enums_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus | PaymentStatus = field(
                    transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}
                )

        assert "Field `status` of `Order` declares `transitions`" in str(exc.value)

    def test_target_from_another_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(
                    transitions={OrderStatus.DRAFT: [PaymentStatus.PAID]}
                )

        assert "`status`" in str(exc.value)
        assert "`PaymentStatus.PAID`" in str(exc.value)

    def test_plain_value_states_raise(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(transitions={"DRAFT": ["PLACED"]})

        assert "`status`" in str(exc.value)
        assert "`'DRAFT'`, `'PLACED'`" in str(exc.value)

    def test_member_of_another_enum_with_an_equal_value_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(
                    transitions={OrderStatus.DRAFT: [PaymentStatus.PLACED]}
                )

        assert "`PaymentStatus.PLACED`" in str(exc.value)

    def test_error_names_every_bad_state_once(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(
                    transitions={
                        "DRAFT": [PaymentStatus.PAID, OrderStatus.PLACED],
                        OrderStatus.PLACED: [PaymentStatus.PAID, "SHIPPED"],
                    }
                )

        assert str(exc.value).endswith(
            "not members of `OrderStatus`: `'DRAFT'`, `PaymentStatus.PAID`, "
            "`'SHIPPED'`."
        )

    def test_members_of_the_field_enum_pass(self):
        class Order(BaseAggregate):
            status: OrderStatus | None = field(transitions=TRANSITIONS)

        assert Order.__protean_field_meta__["status"].transitions == {
            "DRAFT": ["PLACED"],
            "PLACED": ["CONFIRMED"],
        }


class TestStatusMembership:
    def test_members_and_member_values_pass(self):
        class Order(BaseAggregate):
            status = Status(
                OrderStatus,
                transitions={OrderStatus.DRAFT: ["PLACED"], "PLACED": ["CONFIRMED"]},
            )

        assert Order.__protean_field_meta__["status"].transitions == {
            "DRAFT": ["PLACED"],
            "PLACED": ["CONFIRMED"],
        }

    def test_member_of_another_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = Status(
                    OrderStatus,
                    default="DRAFT",
                    transitions={OrderStatus.DRAFT: [PaymentStatus.PAID]},
                )

        assert "`status`" in str(exc.value)
        assert "PAID" in str(exc.value)

    def test_member_of_another_enum_with_an_equal_value_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = Status(
                    OrderStatus,
                    transitions={OrderStatus.DRAFT: [PaymentStatus.PLACED]},
                )

        assert "`PaymentStatus.PLACED`" in str(exc.value)

    def test_iterator_target_from_another_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = Status(
                    OrderStatus,
                    transitions={OrderStatus.DRAFT: iter([PaymentStatus.PLACED])},
                )

        assert "`PaymentStatus.PLACED`" in str(exc.value)

    def test_iterator_targets_are_enforced(self, test_domain):
        @test_domain.aggregate
        class Order:
            status: OrderStatus = field(
                default=OrderStatus.DRAFT,
                transitions={OrderStatus.DRAFT: iter([OrderStatus.PLACED])},
            )

        test_domain.init(traverse=False)

        order = Order()
        order.status = OrderStatus.PLACED
        with pytest.raises(ValidationError):
            order.status = OrderStatus.CONFIRMED

    def test_value_outside_the_enum_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = Status(OrderStatus, transitions={"DRAFT": ["NOPE"]})

        assert "`status`" in str(exc.value)
        assert "`'NOPE'`" in str(exc.value)
        assert "members or member values of `OrderStatus`" in str(exc.value)

    def test_value_map_is_enforced(self, test_domain):
        @test_domain.aggregate
        class Order:
            status = Status(OrderStatus, transitions={"DRAFT": ["PLACED"]})

        test_domain.init(traverse=False)

        order = Order()
        order.status = "PLACED"
        assert order.status == "PLACED"
        with pytest.raises(ValidationError) as exc:
            order.status = "DRAFT"
        assert "'PLACED' is a terminal state" in _messages(exc, "status")

    def test_int_value_map_is_enforced(self, test_domain):
        @test_domain.aggregate
        class Gauge:
            level = Status(Level, default=1, transitions={1: [2]})

        test_domain.init(traverse=False)

        gauge = Gauge()
        gauge.level = 2
        assert gauge.level == 2
        with pytest.raises(ValidationError) as exc:
            gauge.level = 3
        assert "'2' is a terminal state" in _messages(exc, "level")


class TestMalformedMap:
    def test_list_on_field_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(default=OrderStatus.DRAFT, transitions=[])

        assert str(exc.value) == (
            "Field `status` of `Order` declares `transitions` as a `list`. "
            "`transitions` takes a mapping from each state to a list of states."
        )

    def test_list_on_status_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = Status(OrderStatus, transitions=[])

        assert "Field `status` of `Order` declares `transitions` as a `list`" in str(
            exc.value
        )

    def test_scalar_target_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(
                    default=OrderStatus.DRAFT,
                    transitions={OrderStatus.DRAFT: OrderStatus.PLACED},
                )

        assert (
            "declares `transitions` with targets of `OrderStatus.DRAFT` "
            "that are not a list"
        ) in str(exc.value)

    def test_string_target_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status = Status(OrderStatus, transitions={"DRAFT": "PLACED"})

        assert "targets of `'DRAFT'` that are not a list" in str(exc.value)

    def test_none_target_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(BaseAggregate):
                status: OrderStatus = field(
                    default=OrderStatus.DRAFT, transitions={OrderStatus.DRAFT: None}
                )

        assert "targets of `OrderStatus.DRAFT` that are not a list" in str(exc.value)

    def test_list_on_a_command_raises(self):
        from protean.core.command import BaseCommand

        with pytest.raises(IncorrectUsageError) as exc:

            class Place(BaseCommand):
                status = Status(OrderStatus, transitions=[])

        assert "Field `status` of `Place` declares `transitions`" in str(exc.value)
