"""Tests for process manager instances: construction, starting state, equality,
hashing and text forms."""

import operator
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Dict, Identifier, List, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

from .elements import (
    Order,
    OrderFulfillmentPM,
    OrderPlaced,
    Payment,
    PaymentConfirmed,
    PaymentFailed,
    ShipmentDelivered,
    Shipping,
)


class Ticket(BaseAggregate):
    title: String()

    @classmethod
    def open(cls, title: str) -> "Ticket":
        ticket = cls(title=title)
        ticket.raise_(TicketOpened(ticket_id=str(ticket.id)))
        return ticket


class TicketOpened(BaseEvent):
    ticket_id: Identifier()


class TicketPM(BaseProcessManager):
    """Has an explicit identifier field and does not set it in its handler."""

    ticket_id: Identifier(identifier=True)
    tags: List(content_type=String, default=list)
    notes: Dict(default=dict)
    status: String(default="new")
    priority: String(default="normal")

    @handle(TicketOpened, start=True, correlate="ticket_id")
    def on_ticket_opened(self, event: TicketOpened) -> None:
        self.status = "open"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(Payment)
    test_domain.register(PaymentConfirmed, part_of=Payment)
    test_domain.register(PaymentFailed, part_of=Payment)
    test_domain.register(Shipping)
    test_domain.register(ShipmentDelivered, part_of=Shipping)
    test_domain.register(
        OrderFulfillmentPM,
        stream_categories=["test::order", "test::payment", "test::shipping"],
    )
    test_domain.register(Ticket)
    test_domain.register(TicketOpened, part_of=Ticket)
    test_domain.register(TicketPM, stream_categories=["test::ticket"])
    test_domain.init(traverse=False)


def _first_transition_state(test_domain, pm_cls, correlation_value):
    stream_name = f"{pm_cls.meta_.stream_category}-{correlation_value}"
    messages = test_domain.event_store.read(stream_name)
    return messages[0].to_domain_object().state


class TestConstruction:
    def test_template_dict_and_keyword_arguments_are_merged(self):
        """A dict passed positionally supplies values; keyword arguments add to it."""
        pm = OrderFulfillmentPM(
            {"order_id": "ORD-1", "status": "test"},
            payment_id="PAY-1",
        )

        assert pm.to_dict() == {
            "order_id": "ORD-1",
            "payment_id": "PAY-1",
            "status": "test",
        }

    def test_non_dict_positional_argument_is_rejected(self):
        """A positional argument that is not a dict raises TypeError."""
        with pytest.raises(TypeError) as exc:
            OrderFulfillmentPM("not-a-dict")

        assert str(exc.value) == (
            "Positional argument not-a-dict passed must be a dict. "
            "This argument serves as a template for loading common values."
        )


class TestStartingState:
    def test_new_instance_starts_with_field_defaults(self, test_domain):
        """A started PM records the defaults of fields its handler did not set."""
        ticket = Ticket.open(title="Printer jam")
        with UnitOfWork():
            current_domain.repository_for(Ticket).add(ticket)

        state = _first_transition_state(test_domain, TicketPM, ticket.id)

        assert state["tags"] == []
        assert state["notes"] == {}
        assert state["priority"] == "normal"

    def test_identifier_field_is_set_to_the_correlation_value(self, test_domain):
        """A started PM's identifier field holds the correlation value."""
        ticket = Ticket.open(title="Printer jam")
        with UnitOfWork():
            current_domain.repository_for(Ticket).add(ticket)

        state = _first_transition_state(test_domain, TicketPM, ticket.id)

        assert state["ticket_id"] == str(ticket.id)

    def test_transition_without_the_identifier_takes_the_correlation_value(
        self, test_domain
    ):
        """A PM loaded from a transition with no identifier value takes the
        correlation value as its identifier."""
        ticket = Ticket.open(title="Printer jam")
        with UnitOfWork():
            current_domain.repository_for(Ticket).add(ticket)
        stream_name = f"{TicketPM.meta_.stream_category}-{ticket.id}"
        message = test_domain.event_store.read(stream_name)[0]
        transition = message.to_domain_object()
        del transition.state["ticket_id"]
        stored = type(message).from_domain_object(transition)

        pm = TicketPM._from_transitions([stored], str(ticket.id))

        assert pm.ticket_id == str(ticket.id)
        assert pm.status == "open"


class TestToDict:
    def test_to_dict_returns_every_field_value(self):
        """to_dict() returns each declared field, including unset ones as None."""
        pm = OrderFulfillmentPM(order_id="ORD-1", status="awaiting_payment")

        assert pm.to_dict() == {
            "order_id": "ORD-1",
            "payment_id": None,
            "status": "awaiting_payment",
        }


class TestEquality:
    def test_a_started_pm_equals_itself(self):
        pm = TicketPM._load_or_create("T-1", is_start=True)

        assert operator.eq(pm, pm)

    def test_pms_started_with_the_same_correlation_value_are_equal(self):
        assert TicketPM._load_or_create(
            "T-1", is_start=True
        ) == TicketPM._load_or_create("T-1", is_start=True)

    def test_pms_started_with_different_correlation_values_are_not_equal(self):
        assert TicketPM._load_or_create(
            "T-1", is_start=True
        ) != TicketPM._load_or_create("T-2", is_start=True)

    def test_pms_without_an_identifier_field_compare_by_correlation_value(self):
        order_id = str(uuid4())

        assert OrderFulfillmentPM._load_or_create(
            order_id, is_start=True
        ) == OrderFulfillmentPM._load_or_create(order_id, is_start=True)

    def test_pms_of_different_classes_are_not_equal(self):
        """Two classes started with one correlation value are not equal."""
        assert TicketPM._load_or_create(
            "X-1", is_start=True
        ) != OrderFulfillmentPM._load_or_create("X-1", is_start=True)

    def test_a_pm_without_a_correlation_value_equals_only_itself(self):
        """A directly constructed PM has no correlation value."""
        pm = TicketPM(ticket_id="T-1")

        assert operator.eq(pm, pm)
        assert pm != TicketPM(ticket_id="T-1")

    def test_pm_is_not_equal_to_an_object_of_another_type(self):
        """A PM is not equal to a value of a different type."""
        assert TicketPM._load_or_create("T-1", is_start=True) != "T-1"


class TestHash:
    def test_a_pm_hashes_as_its_correlation_value(self):
        pm = OrderFulfillmentPM._load_or_create("ORD-1", is_start=True)

        assert hash(pm) == hash("ORD-1")

    def test_pms_with_the_same_correlation_value_collapse_in_a_set(self):
        pms = {
            TicketPM._load_or_create("T-1", is_start=True),
            TicketPM._load_or_create("T-2", is_start=True),
            TicketPM._load_or_create("T-1", is_start=True),
        }

        assert len(pms) == 2
        assert TicketPM._load_or_create("T-1", is_start=True) in pms
        assert TicketPM._load_or_create("T-2", is_start=True) in pms

    def test_a_pm_without_a_correlation_value_hashes_as_its_object_id(self):
        pm = TicketPM(ticket_id="T-1")

        assert hash(pm) == id(pm)

    def test_pms_without_a_correlation_value_stay_distinct_in_a_set(self):
        """Each PM without a correlation value is a separate set member."""
        pms = {
            TicketPM(ticket_id="T-1"),
            TicketPM(ticket_id="T-1"),
        }

        assert len(pms) == 2


class TestTextForms:
    def test_str_names_the_class_and_lists_the_field_values(self):
        """str() shows the class name and the to_dict() values."""
        pm = OrderFulfillmentPM(order_id="ORD-1")

        assert str(pm) == (
            "OrderFulfillmentPM object "
            "({'order_id': 'ORD-1', 'payment_id': None, 'status': 'new'})"
        )

    def test_repr_wraps_str_in_angle_brackets(self):
        """repr() is the class name and str() inside angle brackets."""
        pm = OrderFulfillmentPM(order_id="ORD-1")

        assert repr(pm) == (
            "<OrderFulfillmentPM: OrderFulfillmentPM object "
            "({'order_id': 'ORD-1', 'payment_id': None, 'status': 'new'})>"
        )
