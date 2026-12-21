from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from protean import Command, CommandHandler
from protean.fields import Float, Identifier, Integer, String
from protean.infra import causation
from protean.infra.causation import CausationNode
from protean.server.engine import Engine
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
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


class PlaceAndConfirmOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)
    customer = String(required=True)
    amount = Float(required=True)


class PlaceAndConfirmHandler(CommandHandler, part_of=Order):
    @handle(PlaceAndConfirmOrder)
    def place_and_confirm(self, command: PlaceAndConfirmOrder) -> None:
        order = Order.place(
            order_id=command.order_id, customer=command.customer, amount=command.amount
        )
        order.confirm()
        current_domain.repository_for(Order).add(order)


class PlaceThenConfirmOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)
    customer = String(required=True)
    amount = Float(required=True)


class PlaceThenConfirmHandler(CommandHandler, part_of=Order):
    @handle(PlaceThenConfirmOrder)
    def place_then_confirm(self, command: PlaceThenConfirmOrder) -> None:
        order = Order.place(
            order_id=command.order_id, customer=command.customer, amount=command.amount
        )
        current_domain.repository_for(Order).add(order)
        current_domain.process(
            ConfirmOrder(order_id=command.order_id), asynchronous=False
        )


class Note(Command, part_of=Order):
    text = String()


class Ticket(Command, part_of=Order):
    number = Integer(identifier=True)


class TicketHandler(CommandHandler, part_of=Order):
    @handle(Ticket)
    def file_ticket(self, command: Ticket) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderConfirmed)
    test_domain.register(OrderShipped)
    test_domain.register(PlaceOrder)
    test_domain.register(ConfirmOrder)
    test_domain.register(ShipOrder)
    test_domain.register(OrderCommandHandler)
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


def _shape(node: CausationNode) -> tuple[str, list]:
    """Return ``(message_type, children shapes)`` with siblings sorted by type."""
    return (node.message_type, sorted(_shape(child) for child in node.children))


class TestTraceCausation:
    @pytest.mark.eventstore
    def test_root_command_returns_single_message(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        root_cmd = commands[0]

        store = test_domain.event_store
        chain = store.trace_causation(root_cmd.metadata.headers.id)

        assert len(chain) == 1
        assert chain[0].metadata.headers.id == root_cmd.metadata.headers.id

    @pytest.mark.eventstore
    def test_event_returns_chain_to_root_command(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        commands = _read_commands(test_domain, order_id)

        store = test_domain.event_store
        chain = store.trace_causation(events[0].metadata.headers.id)

        assert len(chain) == 2
        assert chain[0].metadata.headers.id == commands[0].metadata.headers.id
        assert chain[1].metadata.headers.id == events[0].metadata.headers.id

    @pytest.mark.eventstore
    def test_returns_messages_in_root_to_target_order(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        store = test_domain.event_store
        chain = store.trace_causation(events[0].metadata.headers.id)

        assert chain[0].metadata.domain.causation_id is None
        assert chain[-1].metadata.headers.id == events[0].metadata.headers.id

    @pytest.mark.eventstore
    def test_accepts_message_object(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        store = test_domain.event_store

        chain = store.trace_causation(events[0])
        assert len(chain) == 2

    @pytest.mark.eventstore
    def test_unknown_message_id_raises_value_error(self, test_domain):
        store = test_domain.event_store
        with pytest.raises(ValueError, match="not found in event store"):
            store.trace_causation("nonexistent-message-id")


class TestTraceEffects:
    @pytest.mark.eventstore
    def test_root_command_returns_downstream_events(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        store = test_domain.event_store
        effects = store.trace_effects(commands[0].metadata.headers.id)

        assert len(effects) >= 1
        effect_types = [m.metadata.headers.type for m in effects]
        assert OrderPlaced.__type__ in effect_types

    @pytest.mark.eventstore
    def test_terminal_event_returns_empty(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        # This class registers no OrderPlaced handler, so the event has no effects.
        store = test_domain.event_store
        effects = store.trace_effects(events[0].metadata.headers.id)

        assert effects == []

    @pytest.mark.eventstore
    def test_recursive_false_returns_one_level(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        store = test_domain.event_store
        direct = store.trace_effects(commands[0].metadata.headers.id, recursive=False)

        assert len(direct) >= 1
        for msg in direct:
            assert msg.metadata.domain.causation_id == commands[0].metadata.headers.id

    @pytest.mark.eventstore
    def test_effects_ordered_by_global_position(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )
        test_domain.process(
            ConfirmOrder(order_id=order_id),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        store = test_domain.event_store
        effects = store.trace_effects(commands[0].metadata.headers.id)

        positions = [
            m.metadata.event_store.global_position
            for m in effects
            if m.metadata.event_store
            and m.metadata.event_store.global_position is not None
        ]
        assert positions == sorted(positions)

    @pytest.mark.eventstore
    def test_accepts_message_object(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        store = test_domain.event_store

        effects = store.trace_effects(commands[0])
        assert len(effects) >= 1

    @pytest.mark.eventstore
    def test_unknown_message_id_raises_value_error(self, test_domain):
        store = test_domain.event_store
        with pytest.raises(ValueError, match="not found in event store"):
            store.trace_effects("nonexistent-message-id")


# In the sync path, `UoW.commit()` fires the event handlers while
# `g.message_in_context` still holds the root command. The chained command's
# causation ID is then the root command's ID, as for the root command's events.
class TestTraceEffectsWithChain:
    @pytest.fixture(autouse=True)
    def register_event_handler(self, test_domain):
        test_domain.register(OrderPlacedAutoConfirmHandler)
        test_domain.init(traverse=False)

    @pytest.mark.eventstore
    def test_root_command_effects_include_chained_events(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        commands = _read_commands(test_domain, order_id)
        store = test_domain.event_store
        effects = store.trace_effects(commands[0].metadata.headers.id)

        effect_types = [m.metadata.headers.type for m in effects]
        assert OrderPlaced.__type__ in effect_types
        assert OrderConfirmed.__type__ in effect_types


class TestBuildCausationTree:
    @pytest.mark.eventstore
    def test_single_command_event_chain(self, test_domain, order_id):
        correlation_id = "test-tree-corr-123"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
            correlation_id=correlation_id,
        )

        store = test_domain.event_store
        root = store.build_causation_tree(correlation_id)

        assert root is not None
        assert isinstance(root, CausationNode)
        assert (root.kind, root.message_type) == ("COMMAND", PlaceOrder.__type__)
        assert [(c.kind, c.message_type, c.children) for c in root.children] == [
            ("EVENT", OrderPlaced.__type__, [])
        ]

    @pytest.mark.eventstore
    def test_tree_has_correct_node_attributes(self, test_domain, order_id):
        correlation_id = "test-attrs-corr"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
            correlation_id=correlation_id,
        )

        store = test_domain.event_store
        root = store.build_causation_tree(correlation_id)

        assert root is not None
        assert root.message_id != "?"
        assert root.message_type != "?"
        assert root.kind in ("EVENT", "COMMAND")
        assert root.stream != "?"

    @pytest.mark.eventstore
    def test_returns_none_for_unknown_correlation_id(self, test_domain):
        store = test_domain.event_store
        result = store.build_causation_tree("nonexistent-correlation-id")
        assert result is None

    @pytest.mark.eventstore
    def test_multiple_events_from_single_command(self, test_domain, order_id):
        test_domain.register(PlaceAndConfirmOrder)
        test_domain.register(PlaceAndConfirmHandler)
        test_domain.init(traverse=False)

        correlation_id = "test-multi-corr"
        test_domain.process(
            PlaceAndConfirmOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
            correlation_id=correlation_id,
        )

        store = test_domain.event_store
        root = store.build_causation_tree(correlation_id)

        assert root is not None
        assert root.message_type == PlaceAndConfirmOrder.__type__
        assert [(c.kind, c.message_type, c.children) for c in root.children] == [
            ("EVENT", OrderPlaced.__type__, []),
            ("EVENT", OrderConfirmed.__type__, []),
        ]

    @pytest.mark.eventstore
    def test_chained_tree_structure(self, test_domain, order_id):
        test_domain.register(OrderPlacedAutoConfirmHandler)
        test_domain.init(traverse=False)

        correlation_id = "test-chain-corr"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
            correlation_id=correlation_id,
        )

        store = test_domain.event_store
        root = store.build_causation_tree(correlation_id)

        assert root is not None
        # PlaceOrder -> [OrderPlaced, ConfirmOrder -> [OrderConfirmed]]
        # This is the sync-path shape. The async engine makes OrderPlaced the
        # message in context, so there ConfirmOrder sits under OrderPlaced.
        assert _shape(root) == (
            PlaceOrder.__type__,
            sorted(
                [
                    (OrderPlaced.__type__, []),
                    (ConfirmOrder.__type__, [(OrderConfirmed.__type__, [])]),
                ]
            ),
        )

    @pytest.mark.eventstore
    def test_command_sent_from_a_handler_for_the_same_aggregate_is_its_child(
        self, test_domain, order_id
    ):
        test_domain.register(PlaceThenConfirmOrder)
        test_domain.register(PlaceThenConfirmHandler)
        test_domain.init(traverse=False)

        correlation_id = "test-same-aggregate-corr"
        test_domain.process(
            PlaceThenConfirmOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
            correlation_id=correlation_id,
        )

        root = test_domain.event_store.build_causation_tree(correlation_id)

        assert root is not None
        # PlaceThenConfirmOrder -> [OrderPlaced, ConfirmOrder -> [OrderConfirmed]]
        assert _shape(root) == (
            PlaceThenConfirmOrder.__type__,
            sorted(
                [
                    (OrderPlaced.__type__, []),
                    (ConfirmOrder.__type__, [(OrderConfirmed.__type__, [])]),
                ]
            ),
        )


class TestCommandMessageIds:
    @pytest.mark.eventstore
    def test_commands_for_one_aggregate_get_distinct_ids(self, test_domain, order_id):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )
        test_domain.process(ConfirmOrder(order_id=order_id), asynchronous=False)

        commands = _read_commands(test_domain, order_id)

        assert [c.metadata.headers.type for c in commands] == [
            PlaceOrder.__type__,
            ConfirmOrder.__type__,
        ]
        place_id, confirm_id = (c.metadata.headers.id for c in commands)
        assert place_id != confirm_id
        assert order_id not in (place_id, confirm_id)
        assert {c.metadata.headers.stream for c in commands} == {
            f"{Order.meta_.stream_category}:command-{order_id}"
        }

    @pytest.mark.eventstore
    def test_repeated_command_for_one_aggregate_gets_a_new_id(
        self, test_domain, order_id
    ):
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )
        test_domain.process(
            ShipOrder(order_id=order_id, tracking_number="T-1"), asynchronous=False
        )
        test_domain.process(
            ShipOrder(order_id=order_id, tracking_number="T-1"), asynchronous=False
        )

        ships = [
            c
            for c in _read_commands(test_domain, order_id)
            if c.metadata.headers.type == ShipOrder.__type__
        ]

        assert len(ships) == 2
        assert ships[0].metadata.headers.id != ships[1].metadata.headers.id
        assert ships[0] != ships[1]

    @pytest.mark.eventstore
    def test_command_sent_from_a_handler_names_the_handled_command_as_cause(
        self, test_domain, order_id
    ):
        test_domain.register(PlaceThenConfirmOrder)
        test_domain.register(PlaceThenConfirmHandler)
        test_domain.init(traverse=False)

        test_domain.process(
            PlaceThenConfirmOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        commands = {
            c.metadata.headers.type: c for c in _read_commands(test_domain, order_id)
        }
        place = commands[PlaceThenConfirmOrder.__type__]
        confirm = commands[ConfirmOrder.__type__]

        assert confirm.metadata.headers.id != place.metadata.headers.id
        assert confirm.metadata.domain.causation_id == place.metadata.headers.id

    def test_command_without_identity_field_gets_a_uuid4_id(self, test_domain):
        test_domain.register(Note)
        test_domain.init(traverse=False)

        enriched = test_domain._enrich_command(Note(text="hi"), asynchronous=True)

        message_id = enriched._metadata.headers.id
        assert UUID(message_id).version == 4
        assert enriched._metadata.headers.stream.startswith(
            f"{Order.meta_.stream_category}:command-"
        )

    @pytest.mark.eventstore
    def test_command_with_integer_identity_processes(self, test_domain):
        test_domain.register(Ticket)
        test_domain.register(TicketHandler)
        test_domain.init(traverse=False)

        test_domain.process(Ticket(number=5), asynchronous=False)

        stored = test_domain.event_store.read(
            f"{Order.meta_.stream_category}:command-5"
        )
        assert len(stored) == 1
        assert UUID(stored[0].metadata.headers.id).version == 4

    @pytest.mark.eventstore
    def test_event_raised_on_the_engine_names_the_stored_command_as_cause(
        self, test_domain, order_id
    ):
        test_domain.config["command_processing"] = "async"
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=True,
        )
        commands = _read_commands(test_domain, order_id)
        assert len(commands) == 1
        assert _read_events(test_domain, order_id) == []

        engine = Engine(domain=test_domain, test_mode=True)
        try:
            handled = engine.loop.run_until_complete(
                engine.handle_message(OrderCommandHandler, commands[0])
            )
        finally:
            engine.loop.close()

        assert handled is True
        events = _read_events(test_domain, order_id)
        assert [e.metadata.headers.type for e in events] == [OrderPlaced.__type__]
        assert events[0].metadata.domain.causation_id == commands[0].metadata.headers.id


class TestHelperExtractors:
    def test_extract_message_id_valid(self, test_domain):
        msg = {"metadata": {"headers": {"id": "test-msg-123"}}}
        assert causation._extract_message_id(msg) == "test-msg-123"

    def test_extract_message_id_missing_metadata(self, test_domain):
        assert causation._extract_message_id({}) is None
        assert causation._extract_message_id({"metadata": None}) is None

    def test_extract_message_id_missing_headers(self, test_domain):
        assert causation._extract_message_id({"metadata": {}}) is None
        assert causation._extract_message_id({"metadata": {"headers": None}}) is None

    def test_extract_causation_id_valid(self, test_domain):
        msg = {"metadata": {"domain": {"causation_id": "parent-123"}}}
        assert causation._extract_causation_id(msg) == "parent-123"

    def test_extract_causation_id_none_value(self, test_domain):
        msg = {"metadata": {"domain": {"causation_id": None}}}
        assert causation._extract_causation_id(msg) is None

    def test_extract_correlation_id_valid(self, test_domain):
        msg = {"metadata": {"domain": {"correlation_id": "corr-abc"}}}
        assert causation._extract_correlation_id(msg) == "corr-abc"

    def test_extract_from_malformed_metadata(self, test_domain):
        msg = {"metadata": "not-a-dict"}
        assert causation._extract_message_id(msg) is None
        assert causation._extract_causation_id(msg) is None
        assert causation._extract_correlation_id(msg) is None

        msg2 = {"metadata": {"domain": "not-a-dict"}}
        assert causation._extract_causation_id(msg2) is None
        assert causation._extract_correlation_id(msg2) is None


class TestResolveAndLoadGroupEdgeCases:
    @pytest.mark.eventstore
    def test_message_with_no_headers_raises(self, test_domain):
        store = test_domain.event_store
        msg = MagicMock(spec=Message)
        msg.metadata = None

        with pytest.raises(ValueError, match="Message has no headers.id"):
            causation._resolve_and_load_group(store._adapter, msg)

    @pytest.mark.eventstore
    def test_message_with_no_correlation_id_returns_empty_group(self, test_domain):
        store = test_domain.event_store
        msg = MagicMock(spec=Message)
        msg.metadata = MagicMock()
        msg.metadata.headers = MagicMock()
        msg.metadata.headers.id = "some-msg-id"
        msg.metadata.domain = None

        mid, group = causation._resolve_and_load_group(store._adapter, msg)
        assert mid == "some-msg-id"
        assert group == []


class TestTraceCausationEdgeCases:
    @pytest.mark.eventstore
    def test_causation_id_pointing_outside_group(self, test_domain):
        """When causation_id points to a message outside the group, chain stops.

        Root commands have causation_id=None so they stop naturally.
        This test verifies that trace_causation handles the root correctly
        by stopping when by_id lookup returns None for a causation_id.
        """
        order_id = str(uuid4())
        test_domain.process(
            PlaceOrder(order_id=order_id, customer="Alice", amount=100.0),
            asynchronous=False,
        )

        events = _read_events(test_domain, order_id)
        store = test_domain.event_store

        # The event's causation_id points to the command.
        # The command's causation_id is None, which exits the while loop
        # (current_id becomes None). This confirms the break path
        # for when by_id.get(current_id) returns None is also safe.
        chain = store.trace_causation(events[0].metadata.headers.id)
        assert len(chain) == 2
        assert chain[0].metadata.domain.causation_id is None

    @pytest.mark.eventstore
    def test_message_with_no_correlation_returns_only_self(self, test_domain):
        # A Message with no domain metadata has an empty group, so the chain is empty.
        store = test_domain.event_store
        msg = MagicMock(spec=Message)
        msg.metadata = MagicMock()
        msg.metadata.headers = MagicMock()
        msg.metadata.headers.id = "orphan-msg-id"
        msg.metadata.domain = None

        chain = store.trace_causation(msg)
        assert chain == []

    @pytest.mark.eventstore
    def test_group_member_with_no_headers_id_skipped_in_lookup(self, test_domain):
        store = test_domain.event_store

        original = causation._resolve_and_load_group

        def _patched(adapter, message_id):
            return "target-msg", [
                {
                    "type": "RootCmd",
                    "metadata": {
                        "headers": {"id": "target-msg"},
                        "domain": {"correlation_id": "corr-1", "causation_id": None},
                    },
                    "data": {},
                },
                {
                    "type": "BadMsg",
                    "metadata": {"headers": {}, "domain": {"correlation_id": "corr-1"}},
                    "data": {},
                },
            ]

        causation._resolve_and_load_group = _patched
        try:
            chain = store.trace_causation("target-msg")
            assert len(chain) == 1
        finally:
            causation._resolve_and_load_group = original


class TestTraceEffectsEdgeCases:
    @pytest.mark.eventstore
    def test_child_with_no_headers_id_skipped_in_bfs(self, test_domain):
        store = test_domain.event_store

        original = causation._resolve_and_load_group

        def _patched(adapter, message_id):
            return "root-cmd", [
                {
                    "type": "RootCmd",
                    "metadata": {
                        "headers": {"id": "root-cmd"},
                        "domain": {"correlation_id": "corr-2", "causation_id": None},
                    },
                    "global_position": 1,
                    "data": {},
                },
                {
                    "type": "BadChild",
                    "metadata": {
                        "headers": {},
                        "domain": {
                            "correlation_id": "corr-2",
                            "causation_id": "root-cmd",
                        },
                    },
                    "global_position": 2,
                    "data": {},
                },
            ]

        causation._resolve_and_load_group = _patched
        try:
            effects = store.trace_effects("root-cmd")
            assert effects == []
        finally:
            causation._resolve_and_load_group = original


class TestBuildCausationTreeEdgeCases:
    def test_tree_with_malformed_metadata_string(self, test_domain):
        store = test_domain.event_store

        original = causation.load_correlation_group
        causation.load_correlation_group = lambda adapter, cid: [
            {
                "type": "MalformedEvent",
                "stream_name": "test-stream",
                "global_position": 1,
                "metadata": "not-a-dict",
            }
        ]

        try:
            root = store.build_causation_tree("malformed-corr")
            assert root is not None
            assert root.message_id == "?"
            assert root.message_type == "MalformedEvent"
            assert root.kind == "?"
        finally:
            causation.load_correlation_group = original

    def test_tree_with_malformed_headers_string(self, test_domain):
        store = test_domain.event_store

        original = causation.load_correlation_group
        causation.load_correlation_group = lambda adapter, cid: [
            {
                "type": "MalformedEvent",
                "stream_name": "test-stream",
                "global_position": 1,
                "metadata": {"headers": "not-a-dict", "domain": {"kind": "EVENT"}},
            }
        ]

        try:
            root = store.build_causation_tree("malformed-headers-corr")
            assert root is not None
            assert root.message_id == "?"
            assert root.kind == "EVENT"
        finally:
            causation.load_correlation_group = original

    def test_tree_with_malformed_domain_string(self, test_domain):
        store = test_domain.event_store

        original = causation.load_correlation_group
        causation.load_correlation_group = lambda adapter, cid: [
            {
                "type": "MalformedEvent",
                "stream_name": "test-stream",
                "global_position": 1,
                "metadata": {
                    "headers": {"id": "msg-123"},
                    "domain": "not-a-dict",
                },
            }
        ]

        try:
            root = store.build_causation_tree("malformed-domain-corr")
            assert root is not None
            assert root.message_id == "msg-123"
            assert root.kind == "?"
        finally:
            causation.load_correlation_group = original

    def test_build_tree_with_message_missing_headers_id(self, test_domain):
        store = test_domain.event_store

        original = causation.load_correlation_group
        causation.load_correlation_group = lambda adapter, cid: [
            {
                "type": "GoodEvent",
                "stream_name": "test-stream",
                "global_position": 1,
                "metadata": {
                    "headers": {"id": "root-msg"},
                    "domain": {"kind": "COMMAND", "correlation_id": cid},
                },
            },
            {
                "type": "OrphanEvent",
                "stream_name": "test-stream",
                "global_position": 2,
                "metadata": {
                    "headers": {},
                    "domain": {
                        "kind": "EVENT",
                        "causation_id": "root-msg",
                        "correlation_id": cid,
                    },
                },
            },
        ]

        try:
            root = store.build_causation_tree("missing-hid-corr")
            assert root is not None
            assert root.message_id == "root-msg"
            # The orphan has no headers.id, so the node builder skips it as a child.
            assert len(root.children) == 0
        finally:
            causation.load_correlation_group = original

    def test_root_is_the_earliest_message_caused_outside_the_group(self, test_domain):
        store = test_domain.event_store

        def raw(message_id, causation_id, position):
            return {
                "type": "SomeEvent",
                "stream_name": "test-stream",
                "global_position": position,
                "metadata": {
                    "headers": {"id": message_id},
                    "domain": {"kind": "EVENT", "causation_id": causation_id},
                },
            }

        original = causation.load_correlation_group
        causation.load_correlation_group = lambda adapter, cid: [
            raw("late", "outside-1", 5),
            raw("early", "outside-2", 3),
            raw("child", "early", 4),
        ]

        try:
            root = store.build_causation_tree("external-roots-corr")
            assert root is not None
            assert root.message_id == "early"
            assert [child.message_id for child in root.children] == ["child"]
        finally:
            causation.load_correlation_group = original

    def test_causation_cycle_roots_at_the_first_message(self, test_domain):
        store = test_domain.event_store

        def raw(message_id, causation_id, position):
            return {
                "type": "SomeEvent",
                "stream_name": "test-stream",
                "global_position": position,
                "metadata": {
                    "headers": {"id": message_id},
                    "domain": {"kind": "EVENT", "causation_id": causation_id},
                },
            }

        original = causation.load_correlation_group
        causation.load_correlation_group = lambda adapter, cid: [
            raw("first", "second", 2),
            raw("second", "first", 1),
        ]

        # The root is the first message in load order. The walk stops when the cycle
        # comes back to the root.
        try:
            root = store.build_causation_tree("cycle-corr")
            assert root is not None
            assert root.message_id == "first"
            assert [child.message_id for child in root.children] == ["second"]
            assert root.children[0].children == []
        finally:
            causation.load_correlation_group = original
