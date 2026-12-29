from enum import Enum
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event
from protean.core.aggregate import apply
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.testing import EventLog, given
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class OrderStatus(Enum):
    CREATED = "CREATED"
    CONFIRMED = "CONFIRMED"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    CANCELLED = "CANCELLED"


class OrderCreated(Event, part_of="Order"):
    order_id: str
    customer: str
    amount: float


class OrderConfirmed(Event, part_of="Order"):
    order_id: str


class PaymentInitiated(Event, part_of="Order"):
    order_id: str
    payment_id: str


class OrderCancelled(Event, part_of="Order"):
    order_id: str
    reason: str | None = None


class CreateOrder(Command, part_of="Order"):
    order_id: str = field(identifier=True)
    customer: str
    amount: float


class ConfirmOrder(Command, part_of="Order"):
    order_id: str = field(identifier=True)


class InitiatePayment(Command, part_of="Order"):
    order_id: str = field(identifier=True)
    payment_id: str


class CancelOrder(Command, part_of="Order"):
    order_id: str = field(identifier=True)
    reason: str | None = None


class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    customer: str
    amount: float
    status: OrderStatus | None = None
    payment_id: str | None = None

    @classmethod
    def create(cls, order_id: str, customer: str, amount: float) -> "Order":
        order = cls._create_new(order_id=order_id)
        order.raise_(OrderCreated(order_id=order_id, customer=customer, amount=amount))
        return order

    def confirm(self) -> None:
        if self.status != OrderStatus.CREATED:
            raise ValidationError(
                {"order": [f"Cannot confirm order in status {self.status}"]}
            )
        self.raise_(OrderConfirmed(order_id=self.order_id))

    def initiate_payment(self, payment_id: str) -> None:
        if self.status != OrderStatus.CONFIRMED:
            raise ValidationError({"order": ["Order must be confirmed before payment"]})
        self.raise_(PaymentInitiated(order_id=self.order_id, payment_id=payment_id))

    def cancel(self, reason: str = "") -> None:
        if self.status == OrderStatus.CANCELLED:
            raise ValidationError({"order": ["Order is already cancelled"]})
        self.raise_(OrderCancelled(order_id=self.order_id, reason=reason))

    @apply
    def on_created(self, event: OrderCreated) -> None:
        self.order_id = event.order_id
        self.customer = event.customer
        self.amount = event.amount
        self.status = OrderStatus.CREATED

    @apply
    def on_confirmed(self, event: OrderConfirmed) -> None:
        self.status = OrderStatus.CONFIRMED

    @apply
    def on_payment_initiated(self, event: PaymentInitiated) -> None:
        self.status = OrderStatus.PAYMENT_PENDING
        self.payment_id = event.payment_id

    @apply
    def on_cancelled(self, event: OrderCancelled) -> None:
        self.status = OrderStatus.CANCELLED


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(CreateOrder)
    def handle_create(self, command: CreateOrder) -> str:
        order = Order.create(
            order_id=command.order_id,
            customer=command.customer,
            amount=command.amount,
        )
        current_domain.repository_for(Order).add(order)
        return order.order_id

    @handle(ConfirmOrder)
    def handle_confirm(self, command: ConfirmOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.confirm()
        repo.add(order)

    @handle(InitiatePayment)
    def handle_payment(self, command: InitiatePayment) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.initiate_payment(command.payment_id)
        repo.add(order)

    @handle(CancelOrder)
    def handle_cancel(self, command: CancelOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.cancel(command.reason)
        repo.add(order)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderCreated)
    test_domain.register(OrderConfirmed)
    test_domain.register(PaymentInitiated)
    test_domain.register(OrderCancelled)
    test_domain.register(CreateOrder)
    test_domain.register(ConfirmOrder)
    test_domain.register(InitiatePayment)
    test_domain.register(CancelOrder)
    test_domain.register(OrderCommandHandler)
    test_domain.init(traverse=False)


@pytest.fixture
def order_id():
    return str(uuid4())


@pytest.fixture
def order_created(order_id):
    return OrderCreated(order_id=order_id, customer="Alice", amount=99.99)


@pytest.fixture
def order_confirmed(order_id):
    return OrderConfirmed(order_id=order_id)


@pytest.fixture
def payment_initiated(order_id):
    return PaymentInitiated(order_id=order_id, payment_id="pay-001")


class TestGivenNoHistory:
    @pytest.mark.eventstore
    def test_create_command(self):
        oid = str(uuid4())
        result = given(Order).process(
            CreateOrder(order_id=oid, customer="Alice", amount=50.0)
        )

        assert result.accepted
        assert not result.rejected
        assert result.rejection is None
        assert OrderCreated in result.events
        assert len(result.events) == 1

    @pytest.mark.eventstore
    def test_create_command_aggregate_state(self):
        """The Enum field holds the member."""
        oid = str(uuid4())
        result = given(Order).process(
            CreateOrder(order_id=oid, customer="Bob", amount=123.45)
        )

        assert result.customer == "Bob"
        assert result.amount == 123.45
        assert result.status == OrderStatus.CREATED
        assert result.order_id == oid

    @pytest.mark.eventstore
    def test_create_command_event_attributes(self):
        oid = str(uuid4())
        result = given(Order).process(
            CreateOrder(order_id=oid, customer="Charlie", amount=75.0)
        )

        event = result.events[OrderCreated]
        assert event.order_id == oid
        assert event.customer == "Charlie"
        assert event.amount == 75.0


class TestGivenWithHistory:
    @pytest.mark.eventstore
    def test_single_history_event(self, order_id, order_created):
        """The Enum field holds the member."""
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert result.accepted
        assert result.status == OrderStatus.CONFIRMED
        assert OrderConfirmed in result.events
        assert len(result.events) == 1

    @pytest.mark.eventstore
    def test_multiple_history_events(self, order_id, order_created, order_confirmed):
        """The Enum field holds the member."""
        result = given(Order, order_created, order_confirmed).process(
            InitiatePayment(order_id=order_id, payment_id="pay-42")
        )

        assert result.accepted
        assert result.status == OrderStatus.PAYMENT_PENDING
        assert result.payment_id == "pay-42"
        assert PaymentInitiated in result.events

    @pytest.mark.eventstore
    def test_preserves_aggregate_history_state(self, order_id, order_created):
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert result.customer == "Alice"
        assert result.amount == 99.99


class TestAfterChaining:
    @pytest.mark.eventstore
    def test_after_adds_more_history(self, order_id, order_created, order_confirmed):
        """The Enum field holds the member."""
        result = (
            given(Order, order_created)
            .after(order_confirmed)
            .process(InitiatePayment(order_id=order_id, payment_id="pay-99"))
        )

        assert result.accepted
        assert result.status == OrderStatus.PAYMENT_PENDING

    @pytest.mark.eventstore
    def test_multiple_after_calls(self, order_id, order_created, order_confirmed):
        """The Enum field holds the member."""
        payment = PaymentInitiated(order_id=order_id, payment_id="pay-x")
        result = (
            given(Order, order_created)
            .after(order_confirmed)
            .after(payment)
            .process(CancelOrder(order_id=order_id, reason="Changed mind"))
        )

        assert result.accepted
        assert result.status == OrderStatus.CANCELLED


class TestCommandRejection:
    @pytest.mark.eventstore
    def test_rejected_command(self, order_id, order_created):
        # The order is not confirmed, so InitiatePayment fails.
        result = given(Order, order_created).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert result.rejected
        assert not result.accepted
        assert result.rejection is not None
        assert isinstance(result.rejection, ValidationError)

    @pytest.mark.eventstore
    def test_rejected_events_are_empty(self, order_id, order_created):
        result = given(Order, order_created).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert len(result.events) == 0
        assert PaymentInitiated not in result.events

    @pytest.mark.eventstore
    def test_rejected_aggregate_reflects_pre_command_state(
        self, order_id, order_created
    ):
        """The Enum field holds the member."""
        result = given(Order, order_created).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert result.status == OrderStatus.CREATED
        assert result.customer == "Alice"

    @pytest.mark.eventstore
    def test_rejected_create_command_no_history(self):
        # With no history, the repository finds no order, so ConfirmOrder raises.
        result = given(Order).process(ConfirmOrder(order_id="nonexistent-id"))

        assert result.rejected
        assert result.rejection is not None
        assert len(result.events) == 0
        assert result.aggregate is None

    @pytest.mark.eventstore
    def test_rejection_message(self, order_id, order_created):
        result = given(Order, order_created).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert "must be confirmed" in str(result.rejection)


class TestAggregateResultProperties:
    @pytest.mark.eventstore
    def test_aggregate_property(self, order_id, order_created):
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert result.aggregate is not None
        assert isinstance(result.aggregate, Order)
        assert result.aggregate.order_id == order_id

    @pytest.mark.eventstore
    def test_events_property_returns_event_log(self, order_id, order_created):
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert isinstance(result.events, EventLog)

    @pytest.mark.eventstore
    def test_getattr_proxies_to_aggregate(self, order_id, order_created):
        """The Enum field holds the member."""
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert result.order_id == order_id
        assert result.customer == "Alice"
        assert result.amount == 99.99
        assert result.status == OrderStatus.CONFIRMED

    @pytest.mark.eventstore
    def test_getattr_before_process_raises(self):
        result = given(Order)

        with pytest.raises(AttributeError, match="Did you call .process"):
            _ = result.status

    def test_getattr_private_attribute_raises(self):
        result = given(Order)

        with pytest.raises(AttributeError) as exc_info:
            _ = result._some_private_attr

        assert type(exc_info.value) is AttributeError
        assert str(exc_info.value) == "_some_private_attr"

    def test_repr_pending(self):
        result = given(Order)
        assert "pending" in repr(result)
        assert "Order" in repr(result)

    @pytest.mark.eventstore
    def test_repr_accepted(self, order_id, order_created):
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))
        assert "accepted" in repr(result)

    @pytest.mark.eventstore
    def test_repr_rejected(self, order_id, order_created):
        result = given(Order, order_created).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )
        assert "rejected" in repr(result)


class TestEventCounting:
    @pytest.mark.eventstore
    def test_single_new_event(self, order_id, order_created):
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert len(result.events) == 1
        assert result.events.types == [OrderConfirmed]

    @pytest.mark.eventstore
    def test_new_events_exclude_given_events(
        self, order_id, order_created, order_confirmed
    ):
        result = given(Order, order_created, order_confirmed).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert len(result.events) == 1
        assert result.events.types == [PaymentInitiated]
        assert OrderCreated not in result.events
        assert OrderConfirmed not in result.events

    @pytest.mark.eventstore
    def test_create_command_event_count(self):
        oid = str(uuid4())
        result = given(Order).process(
            CreateOrder(order_id=oid, customer="Eve", amount=200.0)
        )

        assert len(result.events) == 1

    @pytest.mark.eventstore
    def test_new_events_found_past_one_read_page(
        self, small_read_page, order_id, order_created
    ):
        history = [order_created] + [
            OrderConfirmed(order_id=order_id) for _ in range(2 * small_read_page)
        ]
        result = given(Order, *history).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert result.events.types == [PaymentInitiated]
        assert result.all_events.types == [PaymentInitiated]


class TestMethodChaining:
    @pytest.mark.eventstore
    def test_process_returns_self(self, order_id, order_created):
        result_obj = given(Order, order_created)
        returned = result_obj.process(ConfirmOrder(order_id=order_id))

        assert returned is result_obj

    @pytest.mark.eventstore
    def test_after_returns_self(self, order_created, order_confirmed):
        result_obj = given(Order, order_created)
        returned = result_obj.after(order_confirmed)

        assert returned is result_obj

    @pytest.mark.eventstore
    def test_full_fluent_chain(self, order_id, order_created, order_confirmed):
        result = (
            given(Order, order_created)
            .after(order_confirmed)
            .process(InitiatePayment(order_id=order_id, payment_id="pay-chain"))
        )

        assert result.accepted
        assert result.payment_id == "pay-chain"
        assert PaymentInitiated in result.events


class TestMultiCommandChaining:
    @pytest.mark.eventstore
    def test_two_commands(self):
        """The Enum field holds the member."""
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
            .process(ConfirmOrder(order_id=oid))
        )

        assert result.accepted
        assert result.status == OrderStatus.CONFIRMED
        assert result.customer == "Alice"

    @pytest.mark.eventstore
    def test_three_commands(self):
        """The Enum field holds the member."""
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Bob", amount=50.0))
            .process(ConfirmOrder(order_id=oid))
            .process(InitiatePayment(order_id=oid, payment_id="pay-chain"))
        )

        assert result.accepted
        assert result.status == OrderStatus.PAYMENT_PENDING
        assert result.payment_id == "pay-chain"

    @pytest.mark.eventstore
    def test_events_contains_only_last_command(self):
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
            .process(ConfirmOrder(order_id=oid))
        )

        assert len(result.events) == 1
        assert OrderConfirmed in result.events
        assert OrderCreated not in result.events

    @pytest.mark.eventstore
    def test_all_events_contains_all_commands(self):
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
            .process(ConfirmOrder(order_id=oid))
            .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
        )

        assert len(result.all_events) == 3
        assert OrderCreated in result.all_events
        assert OrderConfirmed in result.all_events
        assert PaymentInitiated in result.all_events

    @pytest.mark.eventstore
    def test_all_events_preserves_order(self):
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
            .process(ConfirmOrder(order_id=oid))
        )

        assert result.all_events.types == [OrderCreated, OrderConfirmed]

    @pytest.mark.eventstore
    def test_chaining_with_given_events(self):
        """The Enum field holds the member."""
        oid = str(uuid4())
        order_created = OrderCreated(order_id=oid, customer="Alice", amount=99.99)
        result = (
            given(Order, order_created)
            .process(ConfirmOrder(order_id=oid))
            .process(InitiatePayment(order_id=oid, payment_id="pay-x"))
        )

        assert result.accepted
        assert result.status == OrderStatus.PAYMENT_PENDING
        # events holds only the last command's events.
        assert len(result.events) == 1
        assert PaymentInitiated in result.events
        # all_events holds both commands' events and leaves out the given events.
        assert len(result.all_events) == 2
        assert OrderConfirmed in result.all_events
        assert PaymentInitiated in result.all_events

    @pytest.mark.eventstore
    def test_rejection_mid_chain(self):
        """The Enum field holds the member."""
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
            .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
        )

        assert result.rejected
        assert isinstance(result.rejection, ValidationError)
        assert "must be confirmed" in str(result.rejection)
        # The failed command leaves the state that CreateOrder set.
        assert result.status == OrderStatus.CREATED

    @pytest.mark.eventstore
    def test_rejection_mid_chain_no_new_events(self):
        oid = str(uuid4())
        result = (
            given(Order)
            .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
            .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
        )

        assert len(result.events) == 0

    @pytest.mark.eventstore
    def test_process_returns_self_on_chain(self):
        oid = str(uuid4())
        result = given(Order)
        r1 = result.process(CreateOrder(order_id=oid, customer="A", amount=1.0))
        r2 = r1.process(ConfirmOrder(order_id=oid))

        assert r1 is result
        assert r2 is result

    @pytest.mark.eventstore
    def test_accepted_rejected_reflects_last_command(self):
        oid = str(uuid4())
        result = given(Order).process(
            CreateOrder(order_id=oid, customer="Alice", amount=99.99)
        )
        assert result.accepted

        result.process(InitiatePayment(order_id=oid, payment_id="pay-001"))
        assert result.rejected
        assert not result.accepted


class TestRejectionMessages:
    @pytest.mark.eventstore
    def test_rejection_messages_on_validation_error(self, order_id, order_created):
        result = given(Order, order_created).process(
            InitiatePayment(order_id=order_id, payment_id="pay-001")
        )

        assert result.rejected
        assert "Order must be confirmed before payment" in result.rejection_messages

    @pytest.mark.eventstore
    def test_rejection_messages_when_accepted(self, order_id, order_created):
        result = given(Order, order_created).process(ConfirmOrder(order_id=order_id))

        assert result.rejection_messages == []

    @pytest.mark.eventstore
    def test_rejection_messages_on_non_validation_error(self):
        result = given(Order).process(ConfirmOrder(order_id="nonexistent"))

        assert result.rejected
        assert len(result.rejection_messages) == 1
        assert isinstance(result.rejection_messages[0], str)
