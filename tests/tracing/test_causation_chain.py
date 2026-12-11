from uuid import uuid4

import pytest

from protean.utils.eventing import Message
from tests.tracing.elements import (
    ConfirmOrder,
    Order,
    OrderCommandHandler,
    OrderConfirmed,
    OrderPlaced,
    OrderPlacedAutoConfirmHandler,
    OrderShipped,
    PlaceOrder,
    ShipOrder,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order, event_sourced=True)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(OrderConfirmed, part_of=Order)
    test_domain.register(OrderShipped, part_of=Order)
    test_domain.register(PlaceOrder, part_of=Order)
    test_domain.register(ConfirmOrder, part_of=Order)
    test_domain.register(ShipOrder, part_of=Order)
    test_domain.register(OrderCommandHandler, part_of=Order)
    test_domain.init(traverse=False)


@pytest.fixture
def order_id() -> str:
    return str(uuid4())


def _read_events(test_domain, order_id: str) -> list[Message]:
    stream = f"{Order.meta_.stream_category}-{order_id}"
    return test_domain.event_store.read(stream)


def _read_commands(test_domain, order_id: str) -> list[Message]:
    stream = f"{Order.meta_.stream_category}:command-{order_id}"
    return test_domain.event_store.read(stream)


class TestRootCommandCausation:
    @pytest.mark.eventstore
    def test_root_command_has_no_causation_id(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        assert len(command_messages) >= 1

        root_command = command_messages[0]
        assert root_command.metadata.domain.causation_id is None

    @pytest.mark.eventstore
    def test_independent_commands_both_have_no_causation_id(
        self, test_domain, order_id
    ):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )
        test_domain.process(
            ConfirmOrder(order_id=order_id),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        assert len(command_messages) >= 2

        # Both commands come from domain.process, outside any event handler.
        for cmd_msg in command_messages:
            assert cmd_msg.metadata.domain.causation_id is None


class TestEventCausation:
    @pytest.mark.eventstore
    def test_event_causation_id_equals_command_header_id(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        command_id = command_messages[0].metadata.headers.id

        event_messages = _read_events(test_domain, order_id)
        assert len(event_messages) >= 1

        event_msg = event_messages[0]
        assert event_msg.metadata.domain.causation_id == command_id

    @pytest.mark.eventstore
    def test_multiple_events_from_independent_commands_have_correct_causation(
        self, test_domain, order_id
    ):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )
        test_domain.process(
            ConfirmOrder(order_id=order_id),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        event_messages = _read_events(test_domain, order_id)

        assert len(command_messages) >= 2
        assert len(event_messages) >= 2

        place_cmd_id = command_messages[0].metadata.headers.id
        assert event_messages[0].metadata.domain.causation_id == place_cmd_id

        confirm_cmd_id = command_messages[1].metadata.headers.id
        assert event_messages[1].metadata.domain.causation_id == confirm_cmd_id

    @pytest.mark.eventstore
    def test_event_causation_id_is_different_from_event_id(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        event_messages = _read_events(test_domain, order_id)
        event_msg = event_messages[0]

        assert event_msg.metadata.domain.causation_id is not None
        assert event_msg.metadata.domain.causation_id != event_msg.metadata.headers.id


class TestCausationChainViaEventHandler:
    """In the sync path, chained messages take the root command's context.

    ``UoW.commit()`` fires the event handlers while ``g.message_in_context`` still
    holds the root command.
    """

    @pytest.fixture(autouse=True)
    def register_event_handler(self, test_domain):
        test_domain.register(OrderPlacedAutoConfirmHandler, part_of=Order)
        test_domain.init(traverse=False)

    @pytest.mark.eventstore
    def test_chained_processing_produces_both_events(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        event_messages = _read_events(test_domain, order_id)
        # The auto-confirm handler adds OrderConfirmed to OrderPlaced.
        assert len(event_messages) >= 2

        event_types = [m.metadata.headers.type for m in event_messages]
        assert OrderPlaced.__type__ in event_types
        assert OrderConfirmed.__type__ in event_types

    @pytest.mark.eventstore
    def test_full_chain_events_share_correlation_id(self, test_domain, order_id):
        external_id = "chain-events-corr-xyz"

        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
            correlation_id=external_id,
        )

        event_messages = _read_events(test_domain, order_id)
        assert len(event_messages) >= 2

        for msg in event_messages:
            assert msg.metadata.domain.correlation_id == external_id

    @pytest.mark.eventstore
    def test_chained_events_all_have_causation_ids(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        event_messages = _read_events(test_domain, order_id)
        assert len(event_messages) >= 2

        for msg in event_messages:
            assert msg.metadata.domain.causation_id is not None

    @pytest.mark.eventstore
    def test_chained_events_causation_points_to_root_command(
        self, test_domain, order_id
    ):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        root_cmd_id = command_messages[0].metadata.headers.id

        event_messages = _read_events(test_domain, order_id)
        assert len(event_messages) >= 2

        assert event_messages[0].metadata.domain.causation_id == root_cmd_id

        # In the sync path, the root command also causes OrderConfirmed.
        assert event_messages[1].metadata.domain.causation_id == root_cmd_id

    @pytest.mark.eventstore
    def test_chained_auto_correlation_id_propagates(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        event_messages = _read_events(test_domain, order_id)
        assert len(event_messages) >= 2

        correlation_ids = {m.metadata.domain.correlation_id for m in event_messages}
        assert len(correlation_ids) == 1
        assert None not in correlation_ids


class TestCausationIdPersistence:
    @pytest.mark.eventstore
    def test_causation_id_stored_in_event_store_message(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        command_id = command_messages[0].metadata.headers.id

        event_messages = _read_events(test_domain, order_id)
        assert event_messages[0].metadata.domain.causation_id == command_id

    @pytest.mark.eventstore
    def test_causation_id_in_dict_representation(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        command_id = command_messages[0].metadata.headers.id

        event_messages = _read_events(test_domain, order_id)
        msg_dict = event_messages[0].to_dict()

        assert msg_dict["metadata"]["domain"]["causation_id"] == command_id

    @pytest.mark.eventstore
    def test_root_command_causation_id_none_in_dict(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        command_messages = _read_commands(test_domain, order_id)
        msg_dict = command_messages[0].to_dict()

        assert msg_dict["metadata"]["domain"]["causation_id"] is None
